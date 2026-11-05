"""Real CNC tool history, final STEP topology and verified target identity."""

import json
import math
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import cadquery as cq
import pytest

from app import cad, topology
from app.cad import EPS, _bbox, _make_feature, _rounded_wire, build_geometry, inspect_step
from test_flange_topology import reference
from test_rib_topology import feature, origin, source_face


SIDES = ("Front", "Right", "Back", "Left")
ARCS = ("FrontRight", "RightBack", "BackLeft", "LeftFront")


@pytest.fixture
def made_features(monkeypatch):
    calls, original = [], cad._make_feature

    def tracked(item, *args, **kwargs):
        calls.append(item["feature_id"])
        return original(item, *args, **kwargs)

    monkeypatch.setattr(cad, "_make_feature", tracked)
    return calls


def cnc_project(kind="pocket"):
    project = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())
    project["spec"] = {"process": "cnc"}
    parameters = ({"x": 8, "y": 8, "length": 16, "width": 12, "depth": 6,
                   "corner_radius": 2, "tool_diameter": 4, "tool_length": 20, "min_wall_thickness": 2}
                  if kind == "pocket" else
                  {"x": 20, "y": 15, "hole_diameter": 4, "depth": 12, "tool_length": 20,
                   "counterbore_diameter": 10, "counterbore_depth": 3, "min_edge_distance": 2})
    project["features"] = [
        {"feature_id": "stock", "name": "Stock", "type": "stock", "depends_on": [],
         "created_at": "2026-11-03T18:00:00Z", "parameters": {"length": 40, "width": 30, "height": 20}},
        {"feature_id": "machining", "name": "Machining", "type": kind, "depends_on": ["stock"],
         "created_at": "2026-11-03T18:00:00Z", "parameters": parameters},
    ]
    return project


def scope(project, suffix=None, feature_id="machining"):
    item = feature(project, feature_id)
    if item.get("target_definition_id"):
        definition = next(part for part in project["part_definitions"]
                          if part["definition_id"] == item["target_definition_id"])
        imported = next(record for record in project["step_imports"]
                        if record["import_id"] == definition["import_id"])
        root = ["step", imported["sha256"], imported["import_id"],
                imported.get("assumed_unit", "MM"), definition["source_node_id"]]
    else:
        root = origin(next(part for part in project["features"] if part["type"] == "stock"))
    return [origin(item), root] + ([suffix] if suffix else [])


def key(project, role, suffix=None, feature_id="machining"):
    return topology.source_key("template", scope(project, suffix, feature_id), "face", role)


def edge_key(project, first, second, suffix=None):
    adjacent = sorted(key(project, role, suffix) for role in (first, second))
    return topology.source_key("template", scope(project, suffix), "edge", adjacent)


def direct(project, target=None, feature_id="machining"):
    item = feature(project, feature_id)
    context = {"height": target.BoundingBox().zmax} if target is not None else dict(
        next(part for part in project["features"] if part["type"] == "stock")["parameters"])
    context["_topology_origin"] = scope(project, feature_id=feature_id)[1]
    return _make_feature(item, item["parameters"], context, {}, [], [], [], target_shape=target)


def raw_tool(project, target=None):
    p, kind = feature(project, "machining")["parameters"], feature(project, "machining")["type"]
    bounds = target.BoundingBox() if target is not None else None
    x, y = p["x"] + (bounds.xmin if bounds else 0), p["y"] + (bounds.ymin if bounds else 0)
    top = bounds.zmax if bounds else feature(project, "stock")["parameters"]["height"]
    if kind == "pocket":
        wire = _rounded_wire(p["length"], p["width"], p["corner_radius"], top - p["depth"], x, y)
        return cq.Solid.extrudeLinear(wire, [], cq.Vector(0, 0, p["depth"] + EPS))
    tool = cq.Solid.makeCylinder(p["hole_diameter"] / 2, p["depth"] + EPS,
                                 cq.Vector(x, y, top - p["depth"]))
    if p["counterbore_diameter"]:
        tool = tool.fuse(cq.Solid.makeCylinder(p["counterbore_diameter"] / 2,
                                             p["counterbore_depth"] + EPS,
                                             cq.Vector(x, y, top - p["counterbore_depth"]))).clean()
    return tool


def native_body(project):
    stock = next(item for item in project["features"] if item["type"] == "stock")
    root = _make_feature(stock, stock["parameters"], stock["parameters"], {}, [], [], [])
    return topology.boolean(root, direct(project), "cut", origin(feature(project, "machining")))


def build(project, directory, source=None):
    directory.mkdir(exist_ok=True)
    if source is not None:
        (directory / project["step_imports"][0]["file_name"]).write_bytes(source)
    result = build_geometry(project, directory)
    assert result["status"] == "success", result["diagnostics"]
    step = cq.importers.importStep(str(directory / "model.step")).val()
    assert step.isValid() and step.Volume() == pytest.approx(result["exact"]["volume_mm3"], rel=1e-7)
    if feature(project, "machining").get("target_definition_id"):
        target = feature(project, "machining")["target_definition_id"]
        iid = next(item["instance_id"] for item in project["instances"] if item["definition_id"] == target)
        part = next(item for item in result["parts"] if item["part_id"] == iid)
    else:
        part = next(item for item in result["parts"] if item["part_id"] == "stock")
    assert all(item["design_version"] == project["current_version"] for item in part["topology_refs"])
    return result, part, step


def assert_final(project, part, step, target=None):
    p, kind = feature(project, "machining")["parameters"], feature(project, "machining")["type"]
    top = target.BoundingBox().zmax if target is not None else feature(project, "stock")["parameters"]["height"]
    roles = [("Bottom", None), *((role, None) for role in SIDES)] if kind == "pocket" else [
        ("Bottom", "drill"), ("Side", "drill")]
    if kind == "pocket" and p["corner_radius"] > EPS:
        roles += [(role, None) for role in ARCS]
    if kind == "counterbore" and p["counterbore_diameter"]:
        roles += [("Bottom", "counter"), ("Side", "counter")]
    tool = direct(project, target)
    for role, suffix in roles:
        item = reference(part, key(project, role, suffix))
        expected = source_face(tool, key(project, role, suffix))
        # Cutting the stock truncates tool walls at the actual top, not at top + EPS.
        bounds = _bbox(expected)
        bounds["max"][2] = min(bounds["max"][2], top)
        matches = [face for face in step.Faces() if face.geomType() == expected.geomType()
                   and _bbox(face)["min"] == pytest.approx(bounds["min"], abs=1e-5)
                   and _bbox(face)["max"] == pytest.approx(bounds["max"], abs=1e-5)]
        assert len(matches) == 1, (role, suffix, bounds)
        actual = matches[0]
        assert item["point_mm"] == pytest.approx(actual.Center().toTuple(), abs=1e-5)
        assert item["geometry_type"] == actual.geomType()
        if actual.geomType() == "CYLINDER":
            radius = (p["corner_radius"] if kind == "pocket" else
                      p["hole_diameter"] / 2 if suffix == "drill" else p["counterbore_diameter"] / 2)
            assert actual._geomAdaptor().Cylinder().Radius() == pytest.approx(radius)
            height = p["depth"] if kind == "pocket" else (
                p["depth"] - p["counterbore_depth"] if suffix == "drill" and p["counterbore_diameter"] else
                p["depth"] if suffix == "drill" else p["counterbore_depth"])
            angle = math.pi / 2 if kind == "pocket" else 2 * math.pi
            assert actual.Area() == pytest.approx(angle * radius * height, rel=1e-7)
        else:
            assert item["normal"] == pytest.approx(actual.normalAt().toTuple(), abs=1e-6)
        if role == "Bottom":
            depth = p["counterbore_depth"] if suffix == "counter" else p["depth"]
            assert actual.Center().z == pytest.approx(top - depth)
            area = (p["length"] * p["width"] - (4 - math.pi) * p["corner_radius"] ** 2
                    if kind == "pocket" else math.pi * (p["hole_diameter"] / 2) ** 2
                    if suffix == "drill" else math.pi * (
                        (p["counterbore_diameter"] / 2) ** 2 - (p["hole_diameter"] / 2) ** 2))
            assert actual.Area() == pytest.approx(area, rel=1e-7)
    for suffix in ([None] if kind == "pocket" else ["drill", "counter"]):
        assert not any(key(project, "Top", suffix) in item["source_keys"] for item in part["topology_refs"])
    for role, suffix in ([(role, None) for role in SIDES + (ARCS if p["corner_radius"] else ())]
                         if kind == "pocket" else [("Side", "drill")] + (
                             [("Side", "counter")] if p["counterbore_diameter"] else [])):
        item = reference(part, edge_key(project, "Bottom", role, suffix), "edge")
        status, expected = topology.resolve(tool, "edge", edge_key(project, "Bottom", role, suffix))
        assert status == "unique"
        matches = [edge for edge in step.Edges() if edge.geomType() == expected.geomType()
                   and edge.Center().toTuple() == pytest.approx(expected.Center().toTuple(), abs=1e-5)
                   and edge.Length() == pytest.approx(expected.Length(), rel=1e-7)]
        assert len(matches) == 1
        assert item["point_mm"] == pytest.approx(matches[0].positionAt(.5, mode="length").toTuple(), abs=1e-5)


@pytest.mark.parametrize("kind,radius", [("pocket", 0), ("pocket", 2), ("counterbore", None)])
def test_cnc_tools_and_final_step_preserve_real_recipe_and_authored_faces_edges(tmp_path, kind, radius):
    project = cnc_project(kind)
    if radius is not None:
        feature(project, "machining")["parameters"]["corner_radius"] = radius
    actual, original = direct(project), raw_tool(project)
    assert actual.isValid() and len(actual.Solids()) == 1
    assert actual.Volume() == pytest.approx(original.Volume(), rel=1e-9)
    assert actual.cut(original).Volume() + original.cut(actual).Volume() < 1e-7
    if kind == "pocket":
        assert len(actual.Faces()) == (10 if radius else 6)
        assert all(topology.describe(actual, face)["source_status"] == "unique" for face in actual.Faces())
        assert all(topology.describe(actual, edge)["source_status"] == "unique" for edge in actual.Edges())
    _, part, step = build(project, tmp_path)
    stock = cq.Solid.makeBox(40, 30, 20)
    expected = stock.cut(original).clean()
    assert len(step.Solids()) == 1 and step.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    assert step.cut(expected).Volume() + expected.cut(step).Volume() < 1e-6
    assert_final(project, part, step)


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
def test_cnc_dimensions_stock_size_and_same_process_cache_follow_actual_geometry(tmp_path, kind):
    project = cnc_project(kind)
    _, first, _ = build(project, tmp_path / "first")
    suffix = "counter" if kind == "counterbore" else None
    old_key = key(project, "Bottom", suffix)
    first_point = reference(first, old_key)["point_mm"]
    p = feature(project, "machining")["parameters"]
    p.update(x=12 if kind == "pocket" else 23, y=10 if kind == "pocket" else 17, depth=8 if kind == "pocket" else 14)
    p.update({"length": 18, "width": 14, "corner_radius": 3} if kind == "pocket" else
             {"hole_diameter": 5, "counterbore_diameter": 12, "counterbore_depth": 4})
    feature(project, "stock")["parameters"].update(length=45, width=35, height=24)
    project["current_version"] += 1
    result, changed, step = build(project, tmp_path / "changed")
    assert "machining" in result["recomputed_feature_ids"]
    assert reference(changed, old_key)["point_mm"] != first_point
    assert_final(project, changed, step)
    result, repeated, _ = build(project, tmp_path / "repeated")
    assert "machining" not in result["recomputed_feature_ids"]
    assert reference(repeated, old_key)["fingerprint"] == reference(changed, old_key)["fingerprint"]


def test_pocket_zero_radius_consumes_only_arc_authors_and_restores_same_roles(tmp_path):
    project = cnc_project()
    old = {role: key(project, role) for role in SIDES + ARCS + ("Bottom",)}
    for radius in (2, 0, 3):
        feature(project, "machining")["parameters"]["corner_radius"] = radius
        project["current_version"] += 1
        _, part, step = build(project, tmp_path / f"radius-{radius}")
        assert_final(project, part, step)
        for role in SIDES + ("Bottom",):
            reference(part, old[role])
        for role in ARCS:
            matches = [item for item in part["topology_refs"] if old[role] in item["source_keys"]]
            assert bool(matches) == bool(radius)


def test_counterbore_disable_and_reenable_keeps_drill_and_consumes_ring(tmp_path):
    project = cnc_project("counterbore")
    drill_key, ring_key = key(project, "Bottom", "drill"), key(project, "Bottom", "counter")
    for diameter, depth in ((10, 3), (0, 0), (12, 4)):
        feature(project, "machining")["parameters"].update(counterbore_diameter=diameter, counterbore_depth=depth)
        project["current_version"] += 1
        _, part, step = build(project, tmp_path / f"counter-{diameter}")
        assert_final(project, part, step)
        reference(part, drill_key)
        assert any(ring_key in item["source_keys"] for item in part["topology_refs"]) == bool(diameter)


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
@pytest.mark.parametrize("author", ["stock-id", "stock-created", "machining-created"])
def test_native_cnc_cache_and_sources_require_actual_author_creation(tmp_path, kind, author):
    project = cnc_project(kind)
    _, first, step = build(project, tmp_path / "first")
    suffix = "counter" if kind == "counterbore" else None
    old = key(project, "Bottom", suffix)
    reference(first, old)
    if author == "stock-id":
        feature(project, "stock")["feature_id"] = "replacement-stock"
        feature(project, "machining")["depends_on"] = ["replacement-stock"]
    else:
        feature(project, "stock" if author == "stock-created" else "machining")["created_at"] = "2026-11-04T18:00:00Z"
    project["current_version"] += 1
    result = build_geometry(project, tmp_path / "changed")
    assert result["status"] == "success", result["diagnostics"]
    assert "machining" in result["recomputed_feature_ids"]
    part = next(item for item in result["parts"] if item["kind"] == "manufactured")
    assert not any(old in item["source_keys"] for item in part["topology_refs"])
    new_step = cq.importers.importStep(str(tmp_path / "changed" / "model.step")).val()
    assert new_step.isValid() and new_step.Volume() == pytest.approx(step.Volume(), rel=1e-7)
    reference(part, key(project, "Bottom", suffix))


def test_unrelated_cnc_author_does_not_reseed_or_recompute_existing_tool(tmp_path):
    project = cnc_project()
    second = deepcopy(feature(project, "machining"))
    second.update(feature_id="unrelated", created_at="2026-11-03T19:00:00Z")
    second["parameters"].update(x=28, y=4, length=8, width=8, corner_radius=1)
    project["features"].append(second)
    _, first, _ = build(project, tmp_path / "first")
    original = key(project, "Bottom")
    feature(project, "unrelated")["created_at"] = "2026-11-04T19:00:00Z"
    project["current_version"] += 1
    result, part, step = build(project, tmp_path / "changed")
    assert "machining" not in result["recomputed_feature_ids"] and "unrelated" in result["recomputed_feature_ids"]
    assert reference(part, original)["fingerprint"] == reference(first, original)["fingerprint"]
    assert_final(project, part, step)


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
def test_cnc_actual_split_merge_and_duplicate_sources_are_ambiguous(kind):
    project = cnc_project(kind)
    if kind == "pocket":
        feature(project, "machining")["parameters"]["corner_radius"] = 0
    body = native_body(project)
    suffix = "counter" if kind == "counterbore" else None
    source = key(project, "Bottom", suffix)
    source_face(body, source)
    cutter = cq.Solid.makeBox(1, 32, 14, cq.Vector(19.5 if kind == "counterbore" else 15.5, -1, 7))
    split = topology.boolean(body, cutter, "cut", "split-cnc")
    assert split.isValid() and topology.resolve(split, "face", source)[0] == "ambiguous"
    second = deepcopy(feature(project, "machining"))
    second["feature_id"] = "second"
    second["parameters"].update(x=27 if kind == "counterbore" else 24)
    if kind == "pocket":
        second["parameters"]["length"] = 8
    project["features"].append(second)
    merged = topology.boolean(body, direct(project, feature_id="second"), "cut", origin(second))
    assert merged.isValid() and topology.resolve(merged, "face", source)[0] == "ambiguous"
    duplicate = topology.translated(topology.copy(body), (60, 0, 0))
    copies = topology.attach(cq.Compound.makeCompound([body, duplicate]),
                             {**topology.entries(body), **topology.entries(duplicate)})
    assert copies.isValid() and len(copies.Solids()) == 2
    assert topology.resolve(copies, "face", source)[0] == "ambiguous"


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
def test_cnc_delete_and_same_id_recreate_cannot_restore_old_source(tmp_path, kind):
    project = cnc_project(kind)
    _, part, _ = build(project, tmp_path / "first")
    old = key(project, "Bottom", "counter" if kind == "counterbore" else None)
    reference(part, old)
    machining = project["features"].pop()
    project["current_version"] += 1
    result = build_geometry(project, tmp_path / "deleted")
    assert result["status"] == "success" and result["exact"]["volume_mm3"] == pytest.approx(24000)
    assert not any(old in item["source_keys"] for part in result["parts"] for item in part["topology_refs"])
    machining["created_at"] = "2026-11-05T18:00:00Z"
    project["features"].append(machining)
    project["current_version"] += 1
    _, part, step = build(project, tmp_path / "recreated")
    assert not any(old in item["source_keys"] for item in part["topology_refs"])
    assert_final(project, part, step)


def imported_project(tmp_path, kind="pocket", replacement=False):
    path = tmp_path / ("replacement.step" if replacement else "source.step")
    stock = cq.Solid.makeBox(40, 30, 20)
    if replacement:
        stock = stock.cut(cq.Solid.makeCylinder(1, 2, cq.Vector(2, 2, 0))).clean()
    assembly = cq.Assembly(name="CNC assembly")
    assembly.add(stock, name="Target")
    assembly.add(cq.Solid.makeBox(40, 30, 20), name="Other", loc=cq.Location(cq.Vector(80, 0, 0)))
    assembly.export(str(path), exportType="STEP", unit="MM")
    contents = path.read_bytes()
    inspected = inspect_step(path, "cnc-import")
    project = cnc_project(kind)
    project["step_imports"] = [{"import_id": "cnc-import", "file_name": "imported.step",
                                "original_name": "source.step", "size": len(contents),
                                "sha256": sha256(contents).hexdigest(), "assumed_unit": "MM",
                                "source_units": inspected["source_units"]}]
    project["part_definitions"], project["instances"] = [], []
    for node in inspected["nodes"]:
        nid = node["source_node_id"]
        definition = {"definition_id": f"d-{nid}", "import_id": "cnc-import", "source_node_id": nid,
                      "kind": node["kind"], "name": node["name"],
                      "source_has_geometry": node["source_has_geometry"]}
        if node["name"] == "Target":
            definition.update(kind="manufactured", manufacturing={"process": "cnc"})
            target = definition["definition_id"]
        project["part_definitions"].append(definition)
        project["instances"].append({"instance_id": f"i-{nid}", "definition_id": definition["definition_id"],
                                     "name": node["name"], "pose": node["pose"],
                                     "parent_instance_id": f"i-{node['parent_source_node_id']}" if node["parent_source_node_id"] else None})
    project["features"] = [feature(project, "machining")]
    feature(project, "machining").update(target_definition_id=target, depends_on=[])
    return project, contents, stock


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
def test_targeted_cnc_real_step_replacement_same_bbox_and_verified_identity_invalidate_cache(tmp_path, kind, made_features):
    project, source, stock = imported_project(tmp_path, kind)
    _, part, step = build(project, tmp_path / "first", source)
    old = key(project, "Bottom", "counter" if kind == "counterbore" else None)
    reference(part, old)
    assert len(step.Solids()) == 2
    assert_final(project, part, step, stock)
    made_features.clear()
    replacement, replacement_source, replacement_stock = imported_project(tmp_path, kind, replacement=True)
    assert _bbox(stock) == _bbox(replacement_stock) and replacement_source != source
    project["step_imports"] = replacement["step_imports"]
    project["current_version"] += 1
    result, part, changed = build(project, tmp_path / "changed", replacement_source)
    assert "machining" in made_features
    assert not any(old in item["source_keys"] for item in part["topology_refs"])
    assert changed.Volume() == pytest.approx(step.Volume() - 2 * math.pi, rel=1e-7)
    assert_final(project, part, changed, replacement_stock)
    assert (tmp_path / "first" / "imported.step").read_bytes() == source


@pytest.mark.parametrize("identity", ["import", "unit", "node"])
def test_targeted_cnc_same_bbox_import_unit_and_node_identity_are_part_of_tool_scope(tmp_path, identity, made_features):
    project, source, stock = imported_project(tmp_path)
    _, first, step = build(project, tmp_path / "first", source)
    old = key(project, "Bottom")
    reference(first, old)
    made_features.clear()
    if identity == "import":
        project["step_imports"][0]["import_id"] = "replacement-import"
        for item in project["part_definitions"]:
            item["import_id"] = "replacement-import"
    elif identity == "unit":
        project["step_imports"][0]["assumed_unit"] = "INCH"
    else:
        target, other = [item for item in project["part_definitions"] if item["source_has_geometry"]]
        target["source_node_id"], other["source_node_id"] = other["source_node_id"], target["source_node_id"]
    project["current_version"] += 1
    result, part, changed = build(project, tmp_path / "changed", source)
    assert "machining" in made_features
    assert not any(old in item["source_keys"] for item in part["topology_refs"])
    assert changed.Volume() == pytest.approx(step.Volume(), rel=1e-7)
    assert_final(project, part, changed, stock)


def test_targeted_cnc_default_mm_and_unrelated_shell_identity_do_not_reseed_scope(tmp_path, made_features):
    project, source, stock = imported_project(tmp_path)
    project["step_imports"][0].pop("assumed_unit")
    shell = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())["features"][0]
    shell["parameters"].update(length=18, width=16, height=10, corner_radius=2)
    shell["created_at"] = "2026-11-03T20:00:00Z"
    project["features"].append(shell)
    _, first, _ = build(project, tmp_path / "first", source)
    old = key(project, "Bottom")
    made_features.clear()
    project["step_imports"][0]["assumed_unit"] = "MM"
    shell["created_at"] = "2026-11-04T20:00:00Z"
    project["current_version"] += 1
    result, part, step = build(project, tmp_path / "changed", source)
    assert "machining" not in made_features and "shell" in made_features
    assert reference(part, old)["fingerprint"] == reference(first, old)["fingerprint"]
    wrong = topology.source_key("template", [origin(feature(project, "machining")), origin(shell)], "face", "Bottom")
    assert not any(wrong in item["source_keys"] for item in part["topology_refs"])
    assert len(step.Solids()) == 3
    assert_final(project, part, step, stock)


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
def test_cnc_validated_target_shape_overrides_unrelated_shell_dimensions(kind, tmp_path):
    project, _, stock = imported_project(tmp_path, kind)
    item = feature(project, "machining")
    context = {"height": 1, "length": 1, "width": 1, "_topology_origin": scope(project)[1]}
    tool = _make_feature(item, item["parameters"], context, {}, [], [], [], target_shape=stock)
    expected = raw_tool(project, stock)
    assert tool.isValid() and tool.Volume() == pytest.approx(expected.Volume(), rel=1e-9)
    assert tool.cut(expected).Volume() + expected.cut(tool).Volume() < 1e-7
    bottom = source_face(tool, key(project, "Bottom", "counter" if kind == "counterbore" else None))
    depth = item["parameters"]["counterbore_depth"] if kind == "counterbore" else item["parameters"]["depth"]
    assert bottom.Center().z == pytest.approx(20 - depth)


@pytest.mark.parametrize("kind", ["pocket", "counterbore"])
@pytest.mark.parametrize("invalid", ["orphan-target", "source-hash", "native-without-stock"])
def test_cnc_invalid_actual_target_and_source_guards_preserve_existing_artifacts(tmp_path, invalid, kind):
    if invalid.startswith("native"):
        project, source = cnc_project(kind), None
    else:
        project, source, _ = imported_project(tmp_path, kind)
    directory = tmp_path / "artifacts"
    build(project, directory, source)
    saved = {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file()}
    changed = deepcopy(project)
    changed["current_version"] += 1
    if invalid == "native-without-stock":
        shell = json.loads((Path(__file__).parent / "fixtures" / "enclosure.json").read_text())["features"][0]
        changed["features"][0] = shell
        feature(changed, "machining")["depends_on"] = ["shell"]
    elif invalid == "orphan-target":
        target = deepcopy(next(item for item in changed["part_definitions"] if item["kind"] == "manufactured"))
        target.update(definition_id="orphan", source_node_id="n999999")
        changed["part_definitions"].append(target)
        feature(changed, "machining")["target_definition_id"] = "orphan"
    elif invalid == "source-hash":
        record = changed["step_imports"][0]
        record["sha256"] = "0" * 64
    result = build_geometry(changed, directory)
    assert result["status"] == "geometry_failure" and not result["exact"]["valid"] and result["parts"] == []
    assert any(("step_artifact_hash" if invalid == "source-hash" else "invalid_target") in message
               for message in result["diagnostics"])
    assert {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file()} == saved
