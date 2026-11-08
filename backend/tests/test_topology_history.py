from sketch_fixtures import authored_arc
import cadquery as cq
import pytest
from hashlib import sha256
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

from app import topology
from app.cad import GeometryFailure, _import_topology, _parameters, _recover_datum, build_geometry


def prism(length=10, width=8, height=5, feature="block", origin=(0, 0, 0), order=None):
    corners = [(0, 0), (length, 0), (length, width), (0, width)]
    edges = {f"line{i}": cq.Edge.makeLine(cq.Vector(*point, 0), cq.Vector(*corners[(i + 1) % 4], 0))
             for i, point in enumerate(corners)}
    if order is not None:
        edges = {f"line{i}": edges[f"line{i}"] for i in order}
    return topology.prism(edges, cq.Location(cq.Vector(*origin)), cq.Vector(0, 0, height), feature, "profile")


def test_prism_origins_survive_dimensions_copy_and_placement():
    original = prism()
    resized = prism(12, 9, 7)
    assert len(set(topology.entries(original)).intersection(original.Faces() + original.Edges())) == 18
    assert all(topology.describe(original, item)["source_status"] == "unique"
               for item in topology.entries(original))
    old_keys = {key for keys, _ in topology.entries(original).values() for key in keys}
    assert old_keys == {key for keys, _ in topology.entries(resized).values() for key in keys}
    reordered = prism(12, 9, 7, order=[2, 0, 3, 1])
    assert old_keys == {key for keys, _ in topology.entries(reordered).values() for key in keys}
    for key in old_keys:
        old_item = next(item for item, (keys, _) in topology.entries(resized).items() if key in keys)
        new_item = next(item for item, (keys, _) in topology.entries(reordered).items() if key in keys)
        assert new_item.Center().toTuple() == pytest.approx(old_item.Center().toTuple())
    placed = topology.moved(topology.copy(resized), cq.Location(cq.Vector(20, 30, 40)))
    assert old_keys == {key for keys, _ in topology.entries(placed).values() for key in keys}
    end_key = topology.source_key("prism", "block", "profile", "cap", "end")
    status, face = topology.resolve(placed, "face", end_key)
    assert status == "unique"
    assert face.Center().z == pytest.approx(47)


def test_fillet_keeps_modified_faces_and_reports_consumed_edge_missing():
    original = prism()
    edge_key = topology.source_key("prism", "block", "profile", "vertex", ["line0", "line1"])
    status, edge = topology.resolve(original, "edge", edge_key)
    assert status == "unique"
    rounded = topology.edge_treatment(original, [edge], 1, "fillet", "round")
    assert rounded.isValid()
    assert topology.resolve(rounded, "edge", edge_key)[0] == "missing"
    assert topology.resolve(rounded, "face", topology.source_key("prism", "block", "profile", "cap", "end"))[0] == "unique"
    assert any(face.geomType() == "CYLINDER" and topology.describe(rounded, face)["source_status"] == "unique"
               for face in rounded.Faces())


def test_boolean_split_and_merge_are_explicitly_ambiguous():
    original = prism(20, 10, 5)
    key = topology.source_key("prism", "block", "profile", "cap", "end")
    cutter = prism(2, 12, 7, "cutter", (9, -1, -1))
    split = topology.boolean(original, cutter, "cut", "split")
    assert len(split.Solids()) == 2
    assert topology.resolve(split, "face", key)[0] == "ambiguous"
    adjacent = prism(10, 10, 5, "second", (20, 0, 0))
    merged = topology.boolean(original, adjacent, "fuse", "join")
    assert len(merged.Solids()) == 1
    assert topology.resolve(merged, "face", key)[0] == "ambiguous"


def test_generated_edges_include_untracked_tool_contributors():
    body = prism()
    cutter = cq.Solid.makeCylinder(1, 7, cq.Vector(5, 4, -1))
    operation = BRepAlgoAPI_Cut()
    output = body._bool_op([body], [cutter], operation)
    result = topology.clean(topology.history(output, [body, cutter], operation, "cut"))
    tracked = {cq.Shape.cast(generated) for item in body.Faces() + body.Edges()
               for generated in operation.Generated(item.wrapped)}
    untracked = {cq.Shape.cast(generated) for item in cutter.Faces() + cutter.Edges()
                 for generated in operation.Generated(item.wrapped)}
    intersections = tracked & untracked & set(result.Edges())
    assert len(intersections) == 2
    for edge in intersections:
        source = topology.describe(result, edge)
        assert source["source_status"] == "ambiguous"
        assert source["source_keys"]
        assert topology.resolve(result, "edge", source["source_keys"][0])[0] == "ambiguous"
    cap_key = topology.source_key("prism", "block", "profile", "cap", "end")
    assert topology.resolve(result, "face", cap_key)[0] == "unique"


def test_repeated_source_never_recovers_by_proximity():
    original = prism()
    repeated = topology.moved(topology.copy(original), cq.Location(cq.Vector(5, 0, 0)))
    patterned = topology.boolean(original, repeated, "fuse", "repeat")
    key = topology.source_key("prism", "block", "profile", "cap", "end")
    assert topology.resolve(patterned, "face", key)[0] in ("ambiguous", "missing")


def block_project():
    points = [(0, 0), (20, 0), (20, 12), (0, 12)]
    return {"schema_version": "1.0", "units": "mm", "current_version": 1,
        "features": [{"feature_id": "block", "name": "Block", "type": "extrude", "depends_on": [],
                      "parameters": {"sketch_id": "profile", "length": 10, "reverse": False}}],
        "sketches": [{"sketch_id": "profile", "name": "Rectangle", "plane": "XY", "entities": [
            {"entity_id": f"line{i}", "type": "line", "start": list(point), "end": list(points[(i + 1) % 4])}
            for i, point in enumerate(points)], "constraints": []}],
        "part_definitions": [{"definition_id": "body", "source_part_id": "block", "kind": "manufactured", "datums": []}],
        "instances": [{"instance_id": "block", "definition_id": "body", "name": "Block",
                       "pose": {"translation_mm": [0, 0, 0], "rotation_xyzw": [0, 0, 0, 1]}}]}


@pytest.mark.parametrize("kind", ["fillet", "chamfer"])
def test_selected_edge_feature_rebuilds_after_extrusion_length_changes(tmp_path, kind):
    project = block_project()
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    key = topology.source_key("prism", "block", "profile", "vertex", ["line0", "line1"])
    reference = next(ref for ref in first["parts"][0]["topology_refs"] if key in ref["source_keys"])
    project["current_version"] = 2
    project["features"][0]["parameters"]["length"] = 15
    project["features"].append({"feature_id": "edge-detail", "name": kind, "type": kind, "depends_on": ["block"],
        "parameters": {"target_feature_id": "block", "size": 1, "edge_set": "selected",
                       "edge_reference_id": reference["reference_id"], "edge_fingerprint": reference["fingerprint"],
                       "edge_part_id": "block", "topology_design_version": 1, "edge_source_key": key,
                       "face_reference_id": "", "face_fingerprint": "", "face_part_id": "", "face_topology_design_version": 0}})
    second = build_geometry(project, tmp_path / "second")
    assert second["status"] == "success", second["diagnostics"]
    assert second["bounding_box"]["max"][2] == pytest.approx(15)
    restored = cq.importers.importStep(str(tmp_path / "second" / "model.step")).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() < 20 * 12 * 15
    project["current_version"] = 3
    project["features"][0]["parameters"]["length"] = 18
    third = build_geometry(project, tmp_path / "third")
    assert third["status"] == "success", third["diagnostics"]
    assert third["bounding_box"]["max"][2] == pytest.approx(18)


def test_pattern_feature_retains_both_real_source_descendants_as_ambiguous(tmp_path):
    project = block_project()
    project["sketches"].append({"sketch_id": "pin-profile", "name": "Pin", "plane": "XY", "origin": [4, 4, 9],
                                "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 2}],
                                "constraints": []})
    project["features"].extend([
        {"feature_id": "pin", "name": "Pin", "type": "extrude", "depends_on": ["block"],
         "parameters": {"sketch_id": "pin-profile", "length": 5, "reverse": False}},
        {"feature_id": "array", "name": "Pattern", "type": "pattern", "depends_on": ["block", "pin"],
         "parameters": {"target_feature_id": "pin", "count": 2, "spacing": 8, "axis": "x"}}])
    result = build_geometry(project, tmp_path)
    assert result["status"] == "success", result["diagnostics"]
    key = topology.source_key("prism", "pin", "pin-profile", "cap", "end")
    faces = [ref for ref in result["parts"][0]["topology_refs"] if key in ref["source_keys"]]
    assert len(faces) == 2
    assert all(face["source_status"] == "ambiguous" for face in faces)
    restored = cq.importers.importStep(str(tmp_path / "model.step")).val()
    assert restored.isValid() and len(restored.Solids()) == 1


def test_recreated_same_ids_have_new_source_identity_and_cannot_reuse_cached_shape(tmp_path):
    project = block_project()
    project["features"][0]["created_at"] = "2026-11-02T00:00:00Z"
    project["sketches"][0]["created_at"] = "2026-11-02T00:00:00Z"
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    old_keys = {key for ref in first["parts"][0]["topology_refs"] for key in ref["source_keys"]}
    for index, target in enumerate((project["features"][0], project["sketches"][0])):
        project["current_version"] += 1
        target["created_at"] = "2026-11-02T01:00:00Z"
        rebuilt = build_geometry(project, tmp_path / str(index))
        assert rebuilt["status"] == "success", rebuilt["diagnostics"]
        current_keys = {key for ref in rebuilt["parts"][0]["topology_refs"] for key in ref["source_keys"]}
        assert old_keys.isdisjoint(current_keys)
        assert "block" in rebuilt["recomputed_feature_ids"]
        old_keys = current_keys


def test_datum_recovery_preserves_in_plane_offset_and_rotation():
    key = topology.source_key("prism", "block", "profile", "cap", "end")
    rotation = [0, 0, 0.6, 0.8]
    datum = {"datum_id": "top", "kind": "plane", "pose": {"translation_mm": [2.5, 3, 5], "rotation_xyzw": rotation},
             "topology_source": {"source_key": key, "part_id": "block"}}
    sources = {"definitions": {"body": {"source_part_id": "block"}},
               "instances": [{"definition_id": "body", "instance_id": "block"}]}
    recovered = _recover_datum(prism(height=9), "body", datum, {}, sources)
    assert recovered["status"] == "unique"
    assert recovered["pose"]["translation_mm"] == pytest.approx([2.5, 3, 9])
    assert recovered["pose"]["rotation_xyzw"] == pytest.approx(rotation)


def test_worker_rejects_source_identity_on_an_unselected_edge_treatment():
    feature = {"feature_id": "bad", "type": "fillet", "parameters": {
        "target_feature_id": "block", "size": 1, "edge_set": "all", "edge_reference_id": "",
        "edge_fingerprint": "", "edge_part_id": "", "topology_design_version": 0,
        "face_reference_id": "", "face_fingerprint": "", "face_part_id": "", "face_topology_design_version": 0,
        "edge_source_key": topology.source_key("forged")}}
    with pytest.raises(GeometryFailure, match="all-edge treatment"):
        _parameters(feature)


def test_imported_identity_is_scoped_to_verified_step_content_and_duplicates_are_ambiguous(tmp_path):
    shape = cq.Solid.makeBox(10, 8, 5)
    path = tmp_path / "original.step"
    cq.exporters.export(shape, str(path))
    content = path.read_bytes()
    imported = {"sha256": sha256(content).hexdigest(), "import_id": "import", "assumed_unit": "MM"}
    restored = cq.importers.importStep(str(path)).val()
    seeded = _import_topology(restored, imported, "n000001")
    assert len(set(topology.entries(seeded)).intersection(seeded.Faces() + seeded.Edges())) == 18
    reread = _import_topology(cq.importers.importStep(str(path)).val(), imported, "n000001")
    assert {key for keys, _ in topology.entries(seeded).values() for key in keys} == {
        key for keys, _ in topology.entries(reread).values() for key in keys}
    replacement = tmp_path / "replacement.step"
    replacement.write_bytes(content + b"\n")
    replaced = _import_topology(cq.importers.importStep(str(replacement)).val(),
                               {**imported, "sha256": sha256(replacement.read_bytes()).hexdigest()}, "n000001")
    assert not ({key for keys, _ in topology.entries(seeded).values() for key in keys}
                & {key for keys, _ in topology.entries(replaced).values() for key in keys})
    duplicates = _import_topology(cq.Compound.makeCompound([restored, restored.copy()]), imported, "n000001")
    assert all(topology.describe(duplicates, item)["source_status"] == "ambiguous" for item in topology.entries(duplicates))


def test_shared_profile_edges_keep_solved_wire_geometry_and_only_surviving_authors():
    import math
    from app.cad import _make_feature
    from app.sketch_solver import solve_sketch

    def point(degrees, radius):
        angle = math.radians(degrees)
        return [radius * math.cos(angle), radius * math.sin(angle)]

    entities = [
        authored_arc({"entity_id": "inner-a", "type": "arc", "start": point(30, 3), "through": point(90, 3), "end": point(150, 3)}),
        {"entity_id": "chord-a", "type": "line", "start": point(150, 3), "end": point(30, 3)},
        authored_arc({"entity_id": "inner-b", "type": "arc", "start": point(150, 3), "through": point(90, 3), "end": point(30, 3)}),
        {"entity_id": "radial-start", "type": "line", "start": point(30, 3), "end": point(30, 5)},
        authored_arc({"entity_id": "outer-b", "type": "arc", "start": point(30, 5), "through": point(90, 5), "end": point(150, 5)}),
        {"entity_id": "radial-end", "type": "line", "start": point(150, 5), "end": point(150, 3)},
    ]
    sketch = {"sketch_id": "profile", "name": "Shared arc", "entities": entities,
              "constraints": [{"kind": "fixed", "entity_ids": [item["entity_id"]]} for item in entities]}
    report, wires, edges = solve_sketch(sketch, return_entity_edges=True)
    assert report["closed_wire_count"] == len(wires) == 1
    expected = cq.Solid.extrudeLinear(wires[0], [], cq.Vector(0, 0, 5))
    shape = _make_feature({"type": "extrude", "feature_id": "shared"},
                          {"sketch_id": "profile", "length": 5, "reverse": False},
                          {"length": 1, "width": 1, "height": 1, "wall_thickness": 0, "floor_thickness": 0},
                          {"profile": (report, wires, [0, 0, 0], sketch, edges)}, [], [], [])
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(expected.Volume())
    for author in ("inner-a", "inner-b"):
        key = topology.source_key("prism", "shared", "profile", "entity", author, "side")
        assert topology.resolve(shape, "face", key) == ("missing", None)
    for author in ("chord-a", "radial-start", "outer-b", "radial-end"):
        key = topology.source_key("prism", "shared", "profile", "entity", author, "side")
        assert topology.resolve(shape, "face", key)[0] == "unique"
