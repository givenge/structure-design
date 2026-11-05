import math
from copy import deepcopy
from hashlib import sha256

import cadquery as cq
import pytest

from app import cad, topology
from app.cad import EPS, _bbox, _make_feature, _pose_location, _rounded_wire, build_geometry, inspect_step
from test_flange_topology import flange_project, reference
from test_rib_topology import feature, origin, source_face


SIDES = ("Front", "Right", "Back", "Left")
ARCS = ("FrontRight", "RightBack", "BackLeft", "LeftFront")


@pytest.fixture(autouse=True)
def isolated_cad_cache(monkeypatch):
    monkeypatch.setattr(cad, "_SHAPES", cad.OrderedDict())


@pytest.fixture
def made_features(monkeypatch):
    calls, original = [], cad._make_feature

    def tracked(item, *args, **kwargs):
        calls.append(item["feature_id"])
        return original(item, *args, **kwargs)

    monkeypatch.setattr(cad, "_make_feature", tracked)
    return calls


def cutout_project(shape="slot"):
    project = flange_project()
    project["features"][1] = {
        "feature_id": "cutout", "type": "sheet_cutout", "name": "Cutout", "depends_on": ["blank"],
        "created_at": "2026-11-03T20:00:00Z", "parameters": {
            "shape": shape, "x": 8 if shape == "slot" else 20, "y": 8 if shape == "slot" else 15,
            "length": 16 if shape == "slot" else 8, "width": 12 if shape == "slot" else 8,
            "corner_radius": 2 if shape == "slot" else 0, "min_edge_distance": 4},
    }
    return project


def scope(project, fid="cutout"):
    item = feature(project, fid)
    blank = next(part for part in project["features"] if part["type"] == "sheet_blank"
                 and part.get("target_definition_id") == item.get("target_definition_id"))
    return [origin(item), origin(blank), item["parameters"]["shape"]]


def key(project, role, fid="cutout"):
    return topology.source_key("template", scope(project, fid), "face", role)


def edge_key(project, first, second, fid="cutout"):
    return topology.source_key("template", scope(project, fid), "edge",
                               sorted(key(project, role, fid) for role in (first, second)))


def walls(project):
    p = feature(project, "cutout")["parameters"]
    return ("Side",) if p["shape"] == "hole" else SIDES + (ARCS if p["corner_radius"] > EPS else ())


def direct(project, fid="cutout"):
    item = feature(project, fid)
    blank = next(part for part in project["features"] if part["type"] == "sheet_blank"
                 and part.get("target_definition_id") == item.get("target_definition_id"))
    return _make_feature(item, item["parameters"],
                         {**blank["parameters"], "_topology_origin": origin(blank)}, {}, [], [], [])


def raw_tool(project):
    p, blank = feature(project, "cutout")["parameters"], feature(project, "blank")["parameters"]
    if p["shape"] == "hole":
        return cq.Solid.makeCylinder(p["length"] / 2, blank["thickness"] + 2 * EPS,
                                     cq.Vector(p["x"], p["y"], -EPS))
    wire = _rounded_wire(p["length"], p["width"], p["corner_radius"], -EPS, p["x"], p["y"])
    return cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, blank["thickness"] + 2 * EPS))


def native_body(project):
    blank, item = feature(project, "blank"), feature(project, "cutout")
    root = _make_feature(blank, blank["parameters"], {}, {}, [], [], [])
    return topology.boolean(root, direct(project), "cut", [item["feature_id"], item["created_at"]])


def build(project, directory, source=None):
    directory.mkdir(exist_ok=True)
    if source is not None:
        (directory / project["step_imports"][0]["file_name"]).write_bytes(source)
    result = build_geometry(project, directory)
    assert result["status"] == "success", result["diagnostics"]
    step = cq.importers.importStep(str(directory / "model.step")).val()
    assert step.isValid() and step.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
    target = feature(project, "cutout").get("target_definition_id")
    iid = (next(item["instance_id"] for item in project["instances"] if item["definition_id"] == target) if target else
           next(item["feature_id"] for item in project["features"] if item["type"] == "sheet_blank"))
    part = next(item for item in result["parts"] if item["part_id"] == iid)
    assert all(item["design_version"] == project["current_version"] for item in part["topology_refs"])
    return result, part, step


def assert_final(project, part, step, location=None):
    tool, thickness = direct(project), feature(project, "blank")["parameters"]["thickness"]
    # Tool caps lie outside the blank; the final rims come from the cut builder.
    for cap in ("Bottom", "Top"):
        assert not any(key(project, cap) in item["source_keys"] for item in part["topology_refs"])
        for wall in walls(project):
            assert not any(edge_key(project, cap, wall) in item["source_keys"] for item in part["topology_refs"])
    local = native_body(project)
    expected = topology.moved(local, location) if location is not None else local
    for role in walls(project):
        item, face = reference(part, key(project, role)), source_face(expected, key(project, role))
        matches = [actual for actual in step.Faces() if actual.geomType() == face.geomType()
                   and _bbox(actual)["min"] == pytest.approx(_bbox(face)["min"], abs=1e-5)
                   and _bbox(actual)["max"] == pytest.approx(_bbox(face)["max"], abs=1e-5)
                   and actual.Area() == pytest.approx(face.Area(), rel=1e-7)]
        assert len(matches) == 1, role
        actual = matches[0]
        assert item["point_mm"] == pytest.approx(actual.Center().toTuple(), abs=1e-5)
        if actual.geomType() == "PLANE":
            assert item["normal"] == pytest.approx(actual.normalAt().toTuple(), abs=1e-6)
        else:
            assert actual._geomAdaptor().Cylinder().Radius() == pytest.approx(
                source_face(tool, key(project, role))._geomAdaptor().Cylinder().Radius())
        original = source_face(tool, key(project, role))
        assert face.Area() == pytest.approx(original.Area() * thickness / (thickness + 2 * EPS), rel=1e-7)
        event = [feature(project, "cutout")["feature_id"], feature(project, "cutout")["created_at"]]
        generated = topology.source_key("generated", event, "Edge", [key(project, role)])
        rims = [ref for ref in part["topology_refs"] if ref["kind"] == "edge" and generated in ref["source_keys"]]
        assert len(rims) == 2 and all(ref["source_status"] == "ambiguous" for ref in rims)
        assert topology.resolve(expected, "edge", generated)[0] == "ambiguous"
        assert not any(topology.source_key("generated", origin(feature(project, "cutout")), "Edge", [key(project, role)])
                       in ref["source_keys"] for ref in part["topology_refs"])
        for rim in rims:
            actual_edges = [edge for edge in step.Edges() if edge.geomType() == rim["geometry_type"]
                            and edge.positionAt(.5, mode="length").toTuple() == pytest.approx(rim["point_mm"], abs=1e-5)]
            assert len(actual_edges) == 1
            if location is None:
                assert rim["point_mm"][2] == pytest.approx(0 if rim["point_mm"][2] < thickness / 2 else thickness, abs=1e-7)


@pytest.mark.parametrize("shape,radius", [("hole", 0), ("slot", 0), ("slot", 2)])
def test_sheet_cutout_tool_and_final_step_match_original_recipe_with_real_authors(tmp_path, shape, radius):
    project = cutout_project(shape)
    feature(project, "cutout")["parameters"]["corner_radius"] = radius
    actual, original = direct(project), raw_tool(project)
    assert actual.isValid() and len(actual.Solids()) == 1
    assert actual.Volume() == pytest.approx(original.Volume(), rel=1e-9)
    assert actual.cut(original).Volume() + original.cut(actual).Volume() < 1e-7
    for role in walls(project) + ("Bottom", "Top"):
        source_face(actual, key(project, role))
    assert _bbox(actual)["min"][2] == pytest.approx(-EPS)
    assert _bbox(actual)["max"][2] == pytest.approx(2 + EPS)
    for cap in ("Bottom", "Top"):
        for wall in walls(project):
            assert topology.resolve(actual, "edge", edge_key(project, cap, wall))[0] == "unique"
    _, part, step = build(project, tmp_path)
    expected = cq.Solid.makeBox(50, 40, 2).cut(original).clean()
    assert len(step.Solids()) == 1 and step.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    assert step.cut(expected).Volume() + expected.cut(step).Volume() < 1e-6
    assert_final(project, part, step)
    if shape == "slot":
        boundary = edge_key(project, "Front", "FrontRight" if radius else "Right")
        item = reference(part, boundary, "edge")
        edge = topology.resolve(native_body(project), "edge", boundary)[1]
        assert item["point_mm"] == pytest.approx(edge.positionAt(.5, mode="length").toTuple())
        assert edge.Length() == pytest.approx(2)


@pytest.mark.parametrize("shape", ["hole", "slot"])
def test_sheet_cutout_position_dimensions_thickness_and_warm_cache_follow_real_step(tmp_path, shape, made_features):
    project = cutout_project(shape)
    _, first, _ = build(project, tmp_path / "first")
    old = key(project, walls(project)[0])
    p = feature(project, "cutout")["parameters"]
    p.update(x=14 if shape == "slot" else 23, y=11 if shape == "slot" else 18,
             length=18 if shape == "slot" else 10, width=14 if shape == "slot" else 10)
    if shape == "slot":
        p["corner_radius"] = 3
    feature(project, "blank")["parameters"].update(length=55, width=45, thickness=3)
    project["current_version"] += 1
    made_features.clear()
    _, changed, step = build(project, tmp_path / "changed")
    assert "cutout" in made_features and reference(changed, old)["point_mm"] != reference(first, old)["point_mm"]
    assert_final(project, changed, step)
    made_features.clear()
    _, repeated, _ = build(project, tmp_path / "warm")
    assert not made_features
    assert reference(repeated, old)["fingerprint"] == reference(changed, old)["fingerprint"]


def test_slot_zero_radius_consumes_arc_authors_then_restores_them(tmp_path):
    project = cutout_project()
    sources = {role: key(project, role) for role in SIDES + ARCS}
    for radius in (2, 0, 3):
        feature(project, "cutout")["parameters"]["corner_radius"] = radius
        project["current_version"] += 1
        _, part, step = build(project, tmp_path / f"radius-{radius}")
        assert_final(project, part, step)
        for role in SIDES:
            reference(part, sources[role])
        for role in ARCS:
            assert any(sources[role] in item["source_keys"] for item in part["topology_refs"]) == bool(radius)


def test_sheet_cutout_shape_switch_cannot_reuse_old_slot_or_hole_authors(tmp_path):
    project = cutout_project()
    for shape in ("slot", "hole", "slot"):
        previous = {key(project, role) for role in walls(project)}
        p = feature(project, "cutout")["parameters"]
        switched = shape != p["shape"]
        p.update(shape=shape, length=16 if shape == "slot" else 8, width=12 if shape == "slot" else 8,
                 corner_radius=2 if shape == "slot" else 0)
        project["current_version"] += 1
        _, part, step = build(project, tmp_path / f"shape-{project['current_version']}")
        assert_final(project, part, step)
        if switched:
            assert not any(previous.intersection(item["source_keys"]) for item in part["topology_refs"])


@pytest.mark.parametrize("shape", ["hole", "slot"])
@pytest.mark.parametrize("author", ["blank-id", "blank-created", "cutout-created"])
def test_sheet_cutout_sources_and_cache_require_actual_blank_and_cutout_creation(tmp_path, shape, author, made_features):
    project = cutout_project(shape)
    _, first, before = build(project, tmp_path / "first")
    old = key(project, walls(project)[0])
    reference(first, old)
    if author == "blank-id":
        feature(project, "blank")["feature_id"] = "new-blank"
        feature(project, "cutout")["depends_on"] = ["new-blank"]
    else:
        feature(project, "blank" if author == "blank-created" else "cutout")["created_at"] = "2026-11-04T20:00:00Z"
    project["current_version"] += 1
    made_features.clear()
    _, part, after = build(project, tmp_path / "changed")
    assert "cutout" in made_features
    assert not any(old in item["source_keys"] for item in part["topology_refs"])
    reference(part, key(project, walls(project)[0]))
    assert after.Volume() == pytest.approx(before.Volume(), rel=1e-7)


@pytest.mark.parametrize("shape", ["hole", "slot"])
def test_cutout_delete_and_same_id_recreation_lose_the_old_authors(tmp_path, shape):
    project = cutout_project(shape)
    _, _, before = build(project, tmp_path / "first")
    old, item = key(project, walls(project)[0]), project["features"].pop()
    project["current_version"] += 1
    deleted = build_geometry(project, tmp_path / "deleted")
    assert deleted["status"] == "success"
    assert deleted["exact"]["volume_mm3"] > before.Volume()
    assert not any(old in ref["source_keys"] for part in deleted["parts"] for ref in part["topology_refs"])
    item["created_at"] = "2026-11-04T21:00:00Z"
    project["features"].append(item)
    project["current_version"] += 1
    _, part, step = build(project, tmp_path / "recreated")
    assert not any(old in ref["source_keys"] for ref in part["topology_refs"])
    assert step.Volume() == pytest.approx(before.Volume(), rel=1e-7)
    assert_final(project, part, step)


@pytest.mark.parametrize("shape", ["hole", "slot"])
def test_cutout_split_and_duplicate_walls_remain_ambiguous(shape):
    project = cutout_project(shape)
    feature(project, "cutout")["parameters"]["corner_radius"] = 0
    body, source = native_body(project), key(project, walls(project)[0])
    split_tool = cq.Solid.makeBox(1, 16 if shape == "hole" else 4, 4,
                                  cq.Vector(19.5 if shape == "hole" else 15.5, 7 if shape == "hole" else 6, -1))
    split = topology.boolean(body, split_tool, "cut", "split-sheet-wall")
    assert split.isValid() and topology.resolve(split, "face", source)[0] == "ambiguous"
    duplicate = topology.translated(topology.copy(body), (60, 0, 0))
    copies = topology.attach(cq.Compound.makeCompound([body, duplicate]),
                             {**topology.entries(body), **topology.entries(duplicate)})
    assert copies.isValid() and len(copies.Solids()) == 2
    assert topology.resolve(copies, "face", source)[0] == "ambiguous"


@pytest.mark.parametrize("offset", [0, 8, 16])
def test_slot_coincident_overlapping_and_adjacent_cuts_keep_all_wall_authors_ambiguous(offset):
    project = cutout_project()
    feature(project, "cutout")["parameters"]["corner_radius"] = 0
    second = deepcopy(feature(project, "cutout"))
    second["feature_id"] = "second-cutout"
    second["parameters"]["x"] += offset
    project["features"].append(second)
    merged = topology.boolean(direct(project), direct(project, "second-cutout"), "fuse", "merge-tools")
    blank = feature(project, "blank")["parameters"]
    final = topology.boolean(cq.Solid.makeBox(blank["length"], blank["width"], blank["thickness"]), merged, "cut", "merged-cut")
    assert final.isValid() and len(final.Solids()) == 1
    for role in ("Front", "Back"):
        first, other = key(project, role), key(project, role, "second-cutout")
        assert topology.resolve(final, "face", first)[0] == "ambiguous"
        matches = [face for face in final.Faces() if first in topology.describe(final, face)["source_keys"]]
        assert len(matches) == 1 and other in topology.describe(final, matches[0])["source_keys"]


def imported_project(tmp_path, shape="slot"):
    path = tmp_path / "source.step"
    assembly = cq.Assembly(name="Sheet assembly")
    assembly.add(cq.Solid.makeBox(12, 10, 8), name="Target")
    assembly.add(cq.Solid.makeBox(5, 5, 5), name="Other", loc=cq.Location(cq.Vector(80, 0, 0)))
    assembly.export(str(path), exportType="STEP", unit="MM")
    contents, inspected = path.read_bytes(), inspect_step(path, "sheet-import")
    project = cutout_project(shape)
    project["step_imports"] = [{"import_id": "sheet-import", "file_name": "imported.step",
                                "original_name": "source.step", "size": len(contents),
                                "sha256": sha256(contents).hexdigest(), "assumed_unit": "MM",
                                "source_units": inspected["source_units"]}]
    project["part_definitions"], project["instances"] = [], []
    for node in inspected["nodes"]:
        nid = node["source_node_id"]
        definition = {"definition_id": f"d-{nid}", "import_id": "sheet-import", "source_node_id": nid,
                      "kind": node["kind"], "name": node["name"], "source_has_geometry": node["source_has_geometry"]}
        if node["name"] == "Target":
            definition.update(kind="manufactured", manufacturing={"process": "sheet_metal", "material": {"grade": "SPCC"}})
            target = definition["definition_id"]
        project["part_definitions"].append(definition)
        project["instances"].append({"instance_id": f"i-{nid}", "definition_id": definition["definition_id"],
                                     "name": node["name"], "pose": node["pose"],
                                     "parent_instance_id": f"i-{node['parent_source_node_id']}" if node["parent_source_node_id"] else None})
    for item in project["features"]:
        item["target_definition_id"] = target
    return project, contents


@pytest.mark.parametrize("shape", ["hole", "slot"])
def test_targeted_cutout_uses_actual_blank_not_imported_bounds_or_unrelated_shell_and_follows_pose(tmp_path, shape, made_features):
    project, contents = imported_project(tmp_path, shape)
    project["features"].append({
        "feature_id": "unrelated-shell", "type": "shell", "name": "Other shell", "depends_on": [],
        "created_at": "2026-11-03T20:00:00Z", "parameters": {
            "length": 20, "width": 18, "height": 10, "wall_thickness": 2,
            "floor_thickness": 2, "corner_radius": 2, "draft_angle": 0}})
    _, first, step = build(project, tmp_path / "first", contents)
    assert len(step.Solids()) == 3
    assert_final(project, first, step)
    source = key(project, walls(project)[0])
    wrong = topology.source_key("template", [origin(feature(project, "cutout")), origin(feature(project, "unrelated-shell")), shape],
                                "face", walls(project)[0])
    assert not any(wrong in item["source_keys"] for item in first["topology_refs"])
    feature(project, "unrelated-shell")["created_at"] = "2026-11-04T20:00:00Z"
    project["current_version"] += 1
    made_features.clear()
    _, unchanged, _ = build(project, tmp_path / "unrelated", contents)
    assert "cutout" not in made_features
    assert reference(unchanged, source)["fingerprint"] == reference(first, source)["fingerprint"]
    target = feature(project, "cutout")["target_definition_id"]
    instance = next(item for item in project["instances"] if item["definition_id"] == target)
    parent = next(item for item in project["instances"] if item["instance_id"] == instance["parent_instance_id"])
    parent["pose"] = {"translation_mm": [80, 4, 3], "rotation_xyzw": [0, 0, math.sin(math.pi / 12), math.cos(math.pi / 12)]}
    instance["pose"] = {"translation_mm": [8, 3, 7], "rotation_xyzw": [math.sin(math.pi / 10), 0, 0, math.cos(math.pi / 10)]}
    project["current_version"] += 1
    _, posed, posed_step = build(project, tmp_path / "posed", contents)
    assert_final(project, posed, posed_step, _pose_location(parent["pose"]) * _pose_location(instance["pose"]))
    assert posed_step.Volume() == pytest.approx(step.Volume(), rel=1e-7)
    feature(project, "blank")["created_at"] = "2026-11-04T21:00:00Z"
    project["current_version"] += 1
    made_features.clear()
    _, recreated, _ = build(project, tmp_path / "recreated", contents)
    assert "cutout" in made_features
    assert not any(source in item["source_keys"] for item in recreated["topology_refs"])
    reference(recreated, key(project, walls(project)[0]))


@pytest.mark.parametrize("shape", ["hole", "slot"])
@pytest.mark.parametrize("invalid", ["missing-file", "hash", "ghost-target"])
def test_targeted_cutout_missing_actual_step_source_rejects_and_preserves_old_artifacts(tmp_path, shape, invalid):
    project, contents = imported_project(tmp_path, shape)
    directory = tmp_path / "built"
    build(project, directory, contents)
    artifacts = {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file() and path.name != "imported.step"}
    source = directory / "imported.step"
    if invalid == "missing-file":
        source.unlink()
    elif invalid == "hash":
        source.write_bytes(contents.replace(b"Target", b"Changed", 1))
        project["step_imports"][0]["size"] = source.stat().st_size
    else:
        target = feature(project, "cutout")["target_definition_id"]
        next(item for item in project["part_definitions"] if item["definition_id"] == target)["source_node_id"] = "ghost-node"
    preserved_source = source.read_bytes() if source.exists() else None
    project["current_version"] += 1
    result = build_geometry(project, directory)
    assert result["status"] == "geometry_failure" and not result["exact"]["valid"]
    diagnostic = {"missing-file": "step_artifact_missing", "hash": "step_artifact_hash", "ghost-target": "invalid_target"}[invalid]
    assert any(diagnostic in item for item in result["diagnostics"])
    assert {name: (directory / name).read_bytes() for name in artifacts} == artifacts
    assert (source.read_bytes() if source.exists() else None) == preserved_source


@pytest.mark.parametrize("shape", ["hole", "slot"])
def test_raw_cutout_without_actual_sheet_blank_cannot_be_ignored_as_success(tmp_path, shape):
    project = cutout_project(shape)
    build(project, tmp_path)
    artifacts = {path.name: path.read_bytes() for path in tmp_path.iterdir() if path.is_file()}
    blank = feature(project, "blank")
    blank.update(type="shell", parameters={"length": 50, "width": 40, "height": 20,
                 "wall_thickness": 2, "floor_thickness": 2, "corner_radius": 2, "draft_angle": 0})
    project["current_version"] += 1
    result = build_geometry(project, tmp_path)
    assert result["status"] == "geometry_failure" and result["failed_feature_id"] == "cutout"
    assert any("invalid_target" in item for item in result["diagnostics"])
    assert {name: (tmp_path / name).read_bytes() for name in artifacts} == artifacts
