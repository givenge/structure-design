"""Shared-loft physical STEP boundary evidence; geometric checks never grant identity."""

import json

import cadquery as cq
import pytest
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
from OCP.TopAbs import TopAbs_IN
from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec

from app import topology
from test_coincident_sketch_topology import CONSUMED, SHELL, SURVIVING, shared_arc_sketch, solved
from test_shared_loft_probe import restored_step, sections


def ordered_candidate(count, ruled):
    data, locations, ids = sections(count)
    profiles = []
    operation = BRepOffsetAPI_ThruSections(True, ruled)
    for item, location in zip(data, locations):
        wire, actual = topology._loft_profile_wire(item[4], location)
        assert wire.isValid() and wire.IsClosed()
        assert all(edge in set(wire.Edges()) for edge in actual.values())
        profiles.append((wire, actual))
        operation.AddWire(wire.wrapped)
    operation.Build()
    shape = cq.Shape.cast(operation.Shape())
    generated = {entity_id: set() for entity_id in (*SURVIVING, *CONSUMED)}
    for _, actual in profiles:
        for entity_id, edge in actual.items():
            generated[entity_id].update(cq.Shape.cast(item) for item in operation.Generated(edge.wrapped)
                                        if cq.Shape.cast(item).ShapeType() == "Face")
    assert all(faces and faces <= set(shape.Faces()) for faces in generated.values())
    legacy = cq.Solid.makeLoft([item[1][0].moved(location) for item, location in zip(data, locations)], ruled)
    return shape, generated, legacy


def face_interior_point_and_normal(face):
    surface = BRepAdaptor_Surface(face.wrapped, True)
    u = (surface.FirstUParameter() + surface.LastUParameter()) / 2
    v = (surface.FirstVParameter() + surface.LastVParameter()) / 2
    assert BRepClass_FaceClassifier(face.wrapped, gp_Pnt2d(u, v), 1e-7).State() == TopAbs_IN
    point, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    surface.D1(u, v, point, du, dv)
    normal = du.Crossed(dv)
    assert normal.Magnitude() > 1e-8
    normal.Normalize()
    return point, normal


def face_material_sides(solid, face):
    point, normal = face_interior_point_and_normal(face)
    classifier = BRepClass3d_SolidClassifier(solid.wrapped)
    states = []
    for distance in (-1e-4, 1e-4):
        classifier.Perform(point.Translated(normal.Multiplied(distance)), 1e-7)
        states.append(str(classifier.State()))
    return states


def same_trimmed_face_material(first, second):
    area = first.Area()
    if second.Area() != pytest.approx(area, rel=1e-6, abs=1e-6):
        return False
    common = first.intersect(second).Area()
    return common == pytest.approx(area, rel=1e-6, abs=1e-6)


def same_trimmed_edge_material(first, second):
    length = first.Length()
    return (second.Length() == pytest.approx(length, rel=1e-6, abs=1e-6)
            and sum(edge.Length() for edge in first.intersect(second).Edges())
            == pytest.approx(length, rel=1e-6, abs=1e-6))


def catalogue(shape):
    return {"solids": len(shape.Solids()), "shells": len(shape.Shells()),
            "faces": len(shape.Faces()), "edges": len(shape.Edges()),
            "vertices": len(shape.Vertices()), "volume": shape.Volume()}


def tracked_ordered_candidate(monkeypatch, count, ruled):
    data, locations, ids = sections(count)
    origins = {}
    original_key = topology.source_key
    def record_key(*origin):
        key = original_key(*origin)
        origins[key] = origin
        return key
    with monkeypatch.context() as patch:
        patch.setattr(topology, "_loft_boundary", lambda shape, membranes, caps: shape)
        patch.setattr(topology, "source_key", record_key)
        shape = topology.loft([item[4] for item in data], locations, "shared", ids, ruled,
                              shared_profiles=[True] * count, solver_wires=[item[1][0] for item in data])
    by_entity = {entity_id: [] for entity_id in (*SURVIVING, *CONSUMED)}
    for face in shape.Faces():
        for key in topology.describe(shape, face)["source_keys"]:
            origin = origins[key]
            if len(origin) > 3 and origin[3] in ("generated", "segment"):
                for entity_id in by_entity:
                    if entity_id in repr(origin):
                        by_entity[entity_id].append(face)
    assert all(by_entity.values())
    legacy = cq.Solid.makeLoft([item[1][0].moved(location) for item, location in zip(data, locations)], ruled)
    return shape, by_entity, legacy, origins


def product_loft(count=2, ruled=False, height=8, growth=0, generation=None, reverse_order=False):
    from app.cad import _make_feature, _plane_for_sketch
    ids = [f"section{index}" for index in range(count)]
    data = []
    for index, radius in enumerate((5, 6) if count == 2 else (5, 7, 6)):
        sketch = shared_arc_sketch(radius + growth)
        sketch["sketch_id"] = ids[index]
        sketch["origin"] = [0, 0, index * height / (count - 1)]
        if generation is not None:
            sketch["created_at"] = generation[index + 1]
        item = solved(sketch, origin=sketch["origin"])
        assert item[0]["closed_wire_count"] == len(item[1]) == 1
        if reverse_order:
            item = (*item[:4], dict(reversed(list(item[4].items()))))
        data.append(item)
    feature = {"type": "loft", "feature_id": "shared"}
    if generation is not None:
        feature["created_at"] = generation[0]
    legacy = cq.Solid.makeLoft([item[1][0].moved(_plane_for_sketch(item[0], item[2]).location) for item in data], ruled)
    shape = _make_feature(feature, {"section_sketch_ids": ids, "ruled": ruled}, SHELL,
                          dict(zip(ids, data)), [], [], [])
    return shape, legacy, ids, data


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("count", [2, 3])
def test_product_shared_loft_keeps_real_step_material_and_only_physical_sources(monkeypatch, tmp_path, count, ruled):
    shape, legacy, ids, _ = product_loft(count, ruled)
    assert shape.isValid() and len(shape.Solids()) == len(shape.Shells()) == 1
    assert len(shape.Faces()) == 2 + 4 * (count - 1 if ruled else 1)
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())
    actual = restored_step(shape, tmp_path / "product.step")
    baseline = restored_step(legacy, tmp_path / "legacy.step")
    differences = actual.cut(baseline).Volume(), baseline.cut(actual).Volume()
    print(json.dumps({"product_count": count, "ruled": ruled, "product_volume": shape.Volume(),
                      "legacy_before_product_volume": legacy.Volume(), "step_material_differences": differences}))
    assert all(abs(value) < 1e-6 for value in differences)
    assert catalogue(actual)["faces"] == len(shape.Faces()) and catalogue(actual)["edges"] == len(shape.Edges())
    assert all(sum(same_trimmed_face_material(face, other) for other in actual.Faces()) == 1 for face in shape.Faces())
    assert all(sum(same_trimmed_edge_material(edge, other) for other in actual.Edges()) == 1 for edge in shape.Edges())
    raw, authors, _, _ = tracked_ordered_candidate(monkeypatch, count, ruled)
    for entity_id, faces in authors.items():
        for face in faces:
            for key in topology.describe(raw, face)["source_keys"]:
                status, target = topology.resolve(shape, "face", key)
                if entity_id in CONSUMED:
                    assert status == "missing"
                    assert face_material_sides(shape, face) == face_material_sides(actual, face) == [str(TopAbs_IN)] * 2
                else:
                    assert status == "unique" and same_trimmed_face_material(face, target)
    for role, section_id in (("start", ids[0]), ("end", ids[-1])):
        assert topology.resolve(shape, "face", topology.source_key("loft", "shared", section_id, "cap", role))[0] == "unique"
        for entity_id in SURVIVING:
            key = topology.source_key("loft", "shared", section_id, "section", section_id, "entity", entity_id, "boundary")
            assert topology.resolve(shape, "edge", key)[0] == "unique"
    ambiguous = [edge for edge in shape.Edges() if topology.describe(shape, edge)["source_status"] == "ambiguous"]
    assert len(ambiguous) == (count - 1 if ruled else 1)
    for edge in ambiguous:
        for key in topology.describe(shape, edge)["source_keys"]:
            assert topology.resolve(shape, "edge", key)[0] == "ambiguous"


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("count", [2, 3])
def test_ordered_candidate_actual_step_author_faces_and_material_sides(tmp_path, count, ruled):
    candidate, authors, legacy = ordered_candidate(count, ruled)
    restored = restored_step(candidate, tmp_path / "candidate.step")
    old_step = restored_step(legacy, tmp_path / "legacy.step")
    faces = restored.Faces()
    step_edges = restored.Edges()
    native_edges = candidate.Edges()
    data, _, _ = sections(count)
    material_face, _ = topology._profile_face(data[0][4], cq.Location())
    interior_reference = cq.Solid.extrudeLinear(material_face.outerWire(), [], cq.Vector(0, 0, 8))
    records = {}
    for entity_id, generated in authors.items():
        records[entity_id] = []
        for face in generated:
            matches = [index for index, actual in enumerate(faces) if same_trimmed_face_material(face, actual)]
            assert len(matches) == (2 if entity_id in CONSUMED else 1)
            point, normal = face_interior_point_and_normal(face)
            edge_records = []
            for edge in face.Edges():
                edge_matches = [index for index, actual in enumerate(step_edges) if same_trimmed_edge_material(edge, actual)]
                assert edge_matches
                edge_records.append({"native_edge": native_edges.index(edge), "step_edges": edge_matches,
                                     "step_face_neighbors": [[index for index, item in enumerate(faces)
                                                               if step_edges[match] in item.Edges()]
                                                              for match in edge_matches]})
            record = {"area": face.Area(), "orientation": str(face.wrapped.Orientation()),
                      "point": [point.X(), point.Y(), point.Z()],
                      "normal": [normal.X(), normal.Y(), normal.Z()],
                      "edges": edge_records, "candidate_sides": face_material_sides(candidate, face),
                                       "step_face_indices": matches,
                      "step_orientations": [str(faces[index].wrapped.Orientation()) for index in matches],
                      "step_sides": [face_material_sides(restored, faces[index]) for index in matches]}
            if entity_id in CONSUMED:
                record["repaired_material_sides"] = face_material_sides(interior_reference, face)
                assert record["repaired_material_sides"] == [str(TopAbs_IN), str(TopAbs_IN)]
            records[entity_id].append(record)
    print(json.dumps({"count": count, "ruled": ruled, "candidate": catalogue(candidate),
                      "step": catalogue(restored), "legacy_step": catalogue(old_step),
                      "authors": records}, sort_keys=True))


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("count", [2, 3])
def test_official_clean_history_keeps_membranes_or_invalidates_three_section_ruled_loft(monkeypatch, tmp_path, count, ruled):
    raw, authors, legacy, origins = tracked_ordered_candidate(monkeypatch, count, ruled)
    constructor, operations = topology.ShapeUpgrade_UnifySameDomain, []
    def recorded_clean(*args):
        operation = constructor(*args)
        operations.append(operation)
        return operation
    with monkeypatch.context() as patch:
        patch.setattr(topology, "ShapeUpgrade_UnifySameDomain", recorded_clean)
        cleaned = topology.clean(raw)
    assert len(operations) == 1
    history = operations[0].History()
    cleaned_faces = cleaned.Faces()
    report = {"count": count, "ruled": ruled, "raw": catalogue(raw),
              "clean": catalogue(cleaned), "clean_valid": cleaned.isValid(), "authors": {}}
    for entity_id, faces in authors.items():
        report["authors"][entity_id] = []
        for face in faces:
            modified = [cq.Shape.cast(item) for item in history.Modified(face.wrapped)]
            statuses = [topology.resolve(cleaned, "face", key)[0]
                        for key in topology.describe(raw, face)["source_keys"]]
            report["authors"][entity_id].append({"same_member": face in cleaned_faces,
                "modified_member_count": sum(item in cleaned_faces for item in modified),
                "removed": history.IsRemoved(face.wrapped), "source_statuses": statuses})
    cap_keys = [key for key, origin in origins.items() if origin[3:4] == ("cap",)]
    report["caps"] = [topology.resolve(cleaned, "face", key)[0] for key in cap_keys]
    if cleaned.isValid() and len(cleaned.Solids()) == 1:
        clean_step = restored_step(cleaned, tmp_path / "clean.step")
        baseline = restored_step(legacy, tmp_path / "legacy.step")
        report["clean_step"] = catalogue(clean_step)
        report["material_differences"] = [clean_step.cut(baseline).Volume(), baseline.cut(clean_step).Volume()]
        report["membrane_sides"] = {entity_id: [{"clean": face_material_sides(cleaned, face),
                                                "step": face_material_sides(clean_step, face)}
                                               for face in authors[entity_id]] for entity_id in CONSUMED}
        affected = {key for edge in raw.Edges() for key in topology.describe(raw, edge)["source_keys"]
                    if any(entity_id in repr(origins[key]) for entity_id in CONSUMED)}
        report["inner_origin_edge_statuses"] = [topology.resolve(cleaned, "edge", key)[0] for key in sorted(affected)]
    print(json.dumps(report, sort_keys=True))
    if count == 3 and ruled:
        assert not cleaned.isValid()
        assert len(cleaned.Faces()) == 8 and len(cleaned.Edges()) == 20
        assert all(record["modified_member_count"] == 1 and record["source_statuses"] == ["ambiguous"]
                   for entity_id in CONSUMED for record in report["authors"][entity_id])
    else:
        assert cleaned.isValid() and len(cleaned.Solids()) == len(cleaned.Shells()) == 1
        assert len(cleaned.Faces()) == 8 and len(cleaned.Edges()) == 18
        assert all(abs(value) < 1e-6 for value in report["material_differences"])
        assert all(record["same_member"] and record["source_statuses"] == ["unique"]
                   for records in report["authors"].values() for record in records)
        assert all(states != [str(TopAbs_IN), str(TopAbs_IN)]
                   for records in report["membrane_sides"].values() for record in records for states in record.values())
    assert report["caps"] == ["unique", "unique"]


def remove_membranes_with_formal_sewing_history(raw, authors, origins):
    from types import SimpleNamespace
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.BRepLib import BRepLib
    from OCP.BRepTools import BRepTools_ReShape
    from OCP.ShapeBuild import ShapeBuild_ReShape
    from OCP.ShapeFix import ShapeFix_Face
    reshape = BRepTools_ReShape()
    for entity_id in CONSUMED:
        for face in authors[entity_id]:
            reshape.Remove(face.wrapped)
    removed = topology.history(cq.Shape.cast(reshape.Apply(raw.wrapped)), [raw], reshape.History())
    context, cap_records = ShapeBuild_ReShape(), []
    for key, origin in origins.items():
        if origin[3:4] != ("cap",):
            continue
        status, face = topology.resolve(removed, "face", key)
        assert status == "unique"
        fixer = ShapeFix_Face(face.wrapped)
        fixer.SetContext(context)
        fixer.FixOrientation()
        fixer.Perform()
        result = fixer.Result()
        cap_records.append({"before_area": face.Area(), "before_edges": len(face.Edges()),
                            "after_area": cq.Face(result).Area(), "after_edges": len(cq.Face(result).Edges())})
        if not result.IsSame(face.wrapped):
            context.Replace(face.wrapped, result)
    capped = topology.history(cq.Shape.cast(context.Apply(removed.wrapped)), [removed], context.History())
    sewing = BRepBuilderAPI_Sewing(1e-6)
    sewing.Add(capped.wrapped)
    sewing.Perform()
    def modified(shape):
        targets = []
        if sewing.IsModified(shape):
            targets.append(sewing.Modified(shape))
        if sewing.IsModifiedSubShape(shape):
            targets.append(sewing.ModifiedSubShape(shape))
        return [item for item in targets if not item.IsNull()]
    history = SimpleNamespace(Modified=modified)
    sewn = topology.history(cq.Shape.cast(sewing.SewedShape()), [capped], history)
    fixed = sewn
    if len(sewn.Shells()) == 1 and sewing.NbFreeEdges() == 0:
        fixed = cq.Solid.makeSolid(sewn.Shells()[0])
        BRepLib.OrientClosedSolid_s(fixed.wrapped)
        topology.attach(fixed, topology.entries(sewn))
    return removed, fixed, reshape.History(), sewing, cap_records, capped


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("count", [2, 3])
def test_formal_face_removal_and_sewing_history_keep_actual_loft_material_and_boundary(monkeypatch, tmp_path, count, ruled):
    raw, authors, legacy, origins = tracked_ordered_candidate(monkeypatch, count, ruled)
    removed, fixed, removal_history, sewing, cap_records, _ = remove_membranes_with_formal_sewing_history(raw, authors, origins)
    report = {"count": count, "ruled": ruled, "raw": catalogue(raw),
              "removed": catalogue(removed), "removed_valid": removed.isValid(),
              "fixed": catalogue(fixed), "fixed_valid": fixed.isValid(), "authors": {},
              "cap_repair": cap_records,
              "sewing_free_edges": sewing.NbFreeEdges(), "sewing_multiple_edges": sewing.NbMultipleEdges()}
    for entity_id, faces in authors.items():
        report["authors"][entity_id] = [{
            "removed": removal_history.IsRemoved(face.wrapped),
            "same_final_face": face in fixed.Faces(),
            "source_statuses": [topology.resolve(fixed, "face", key)[0]
                                for key in topology.describe(raw, face)["source_keys"]]}
            for face in faces]
    cap_keys = [key for key, origin in origins.items() if origin[3:4] == ("cap",)]
    report["caps"] = [topology.resolve(fixed, "face", key)[0] for key in cap_keys]
    if fixed.isValid() and len(fixed.Solids()) == 1:
        actual = restored_step(fixed, tmp_path / "fixed.step")
        baseline = restored_step(legacy, tmp_path / "legacy.step")
        report["step"] = catalogue(actual)
        report["material_differences"] = [actual.cut(baseline).Volume(), baseline.cut(actual).Volume()]
        report["self"] = [fixed.intersect(fixed).Volume(), fixed.cut(fixed).Volume()]
        report["membrane_sides"] = {entity_id: [{"fixed": face_material_sides(fixed, face),
                                                "step": face_material_sides(actual, face)}
                                               for face in authors[entity_id]] for entity_id in CONSUMED}
        report["step_face_matches"] = [sum(same_trimmed_face_material(face, other) for other in actual.Faces())
                                       for face in fixed.Faces()]
        report["step_edge_matches"] = [sum(same_trimmed_edge_material(edge, other) for other in actual.Edges())
                                       for edge in fixed.Edges()]
        report["face_statuses"] = [topology.describe(fixed, face)["source_status"] for face in fixed.Faces()]
    print(json.dumps(report, sort_keys=True))
    assert fixed.isValid() and len(fixed.Solids()) == len(fixed.Shells()) == 1
    assert all(abs(value) < 1e-6 for value in report["material_differences"])
    assert report["self"][0] == pytest.approx(fixed.Volume(), rel=1e-7) and report["self"][1] < 1e-6
    assert report["caps"] == ["unique", "unique"]
    assert all(status == "unique" for entity_id in SURVIVING for record in report["authors"][entity_id]
               for status in record["source_statuses"])
    assert all(record["removed"] and record["source_statuses"] == ["missing"]
               for entity_id in CONSUMED for record in report["authors"][entity_id])
    assert all(states == [str(TopAbs_IN), str(TopAbs_IN)]
               for records in report["membrane_sides"].values() for record in records for states in record.values())
    assert all(count == 1 for count in report["step_face_matches"] + report["step_edge_matches"])
    assert all(status == "unique" for status in report["face_statuses"])


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("count", [2, 3])
def test_formal_sewing_merges_duplicate_loft_trajectories_with_ambiguous_sources(monkeypatch, count, ruled):
    raw, authors, _, origins = tracked_ordered_candidate(monkeypatch, count, ruled)
    _, fixed, _, sewing, _, capped = remove_membranes_with_formal_sewing_history(raw, authors, origins)
    members, contributors = set(fixed.Edges()), {}
    for edge in capped.Edges():
        targets = [edge] if edge in members else []
        if sewing.IsModified(edge.wrapped):
            targets.append(cq.Shape.cast(sewing.Modified(edge.wrapped)))
        if sewing.IsModifiedSubShape(edge.wrapped):
            targets.append(cq.Shape.cast(sewing.ModifiedSubShape(edge.wrapped)))
        for target in targets:
            if target in members:
                contributors.setdefault(target, set()).add(edge)
    merged = {target: sources for target, sources in contributors.items() if len(sources) > 1}
    inner_edges = {edge for entity_id in CONSUMED for face in authors[entity_id] for edge in face.Edges()}
    outer_edges = {edge for entity_id in SURVIVING for face in authors[entity_id] for edge in face.Edges()}
    inner_only = inner_edges - outer_edges
    inner_keys = {key for edge in inner_only for key in topology.describe(raw, edge)["source_keys"]}
    print(json.dumps({"count": count, "ruled": ruled,
        "merged": [{"input_count": len(inputs), "status": topology.describe(fixed, target)["source_status"],
                    "source_key_count": len(topology.describe(fixed, target)["source_keys"])}
                   for target, inputs in merged.items()],
        "inner_only_key_statuses": [topology.resolve(fixed, "edge", key)[0] for key in sorted(inner_keys)]}, sort_keys=True))
    assert merged
    assert all(topology.describe(fixed, target)["source_status"] == "ambiguous" for target in merged)
    assert all(topology.resolve(fixed, "edge", key)[0] == "missing" for key in inner_keys)


GENERATIONS = ["2026-11-04T00:00:00Z", "2026-11-04T00:01:00Z",
               "2026-11-04T00:02:00Z", "2026-11-04T00:03:00Z"]


def loft_source_keys(shape, kind=None):
    members = shape.Faces() if kind == "face" else topology._members(shape)
    return {key for item in members for key in topology.describe(shape, item)["source_keys"]}


def assert_loft_legacy_material(shape, legacy, directory, name):
    actual = restored_step(shape, directory / f"{name}.step")
    baseline = restored_step(legacy, directory / f"{name}-legacy.step")
    assert abs(actual.cut(baseline).Volume()) < 1e-6
    assert abs(baseline.cut(actual).Volume()) < 1e-6
    return actual


@pytest.mark.parametrize("ruled", [False, True])
@pytest.mark.parametrize("count", [2, 3])
def test_product_shared_loft_parameters_and_input_order_keep_actual_sources_and_step(tmp_path, count, ruled):
    before, _, _, _ = product_loft(count, ruled)
    resized, legacy, ids, _ = product_loft(count, ruled, height=13, growth=1)
    assert resized.Volume() > before.Volume()
    assert loft_source_keys(resized) == loft_source_keys(before)
    assert_loft_legacy_material(resized, legacy, tmp_path, "resized")
    reordered, reordered_legacy, _, _ = product_loft(count, ruled, height=13, growth=1, reverse_order=True)
    assert_loft_legacy_material(reordered, reordered_legacy, tmp_path, "reordered")
    assert loft_source_keys(reordered, "face") == loft_source_keys(resized, "face")
    for key in loft_source_keys(before, "face"):
        assert topology.resolve(reordered, "face", key)[0] == "unique"
    for role, section_id in (("start", ids[0]), ("end", ids[-1])):
        key = topology.source_key("loft", "shared", section_id, "cap", role)
        status, cap = topology.resolve(reordered, "face", key)
        assert status == "unique"
        assert cap.Center().z == pytest.approx(0 if role == "start" else 13)
        for entity_id in SURVIVING:
            boundary = topology.source_key("loft", "shared", section_id,
                                           "section", section_id, "entity", entity_id, "boundary")
            assert topology.resolve(reordered, "edge", boundary)[0] == "unique"


@pytest.mark.parametrize("changed", [0, 1, 2, 3], ids=["feature", "first", "middle", "last"])
def test_product_shared_loft_creation_identity_invalidates_only_its_real_source_scope(tmp_path, changed):
    before, _, ids, _ = product_loft(3, generation=GENERATIONS)
    generations = list(GENERATIONS)
    generations[changed] = "2026-11-04T01:00:00Z"
    after, legacy, _, _ = product_loft(3, generation=generations)
    assert_loft_legacy_material(after, legacy, tmp_path, "recreated")
    assert after.Volume() == pytest.approx(before.Volume(), rel=1e-7)
    old_keys, new_keys = loft_source_keys(before), loft_source_keys(after)
    assert old_keys and new_keys and old_keys - new_keys
    if changed == 0:
        assert old_keys.isdisjoint(new_keys)
    for role, section_index in (("start", 0), ("end", 2)):
        key = topology.source_key("loft", "shared", ids[section_index],
                                  [GENERATIONS[0], GENERATIONS[section_index + 1]], "cap", role)
        expected = "missing" if changed in (0, section_index + 1) else "unique"
        assert topology.resolve(before, "face", key)[0] == "unique"
        assert topology.resolve(after, "face", key)[0] == expected
    cap_keys = {topology.source_key("loft", "shared", ids[index],
                                   [GENERATIONS[0], GENERATIONS[index + 1]], "cap", role)
                for role, index in (("start", 0), ("end", 2))}
    for key in loft_source_keys(before, "face") - cap_keys:
        assert topology.resolve(after, "face", key)[0] == "missing"


def loft_build_project(height=8, growth=0):
    from test_topology_history import block_project
    project = block_project()
    ids = ["section0", "section1", "section2"]
    project["features"][0].update(type="loft", created_at=GENERATIONS[0],
                                  parameters={"section_sketch_ids": ids, "ruled": False})
    project["sketches"] = []
    for index, radius in enumerate((5, 7, 6)):
        sketch = shared_arc_sketch(radius + growth)
        sketch.update(sketch_id=ids[index], origin=[0, 0, index * height / 2], created_at=GENERATIONS[index + 1])
        project["sketches"].append(sketch)
    return project


def build_loft_source_keys(result):
    return {key for item in result["parts"][0]["topology_refs"] for key in item["source_keys"]}


def test_product_shared_loft_cache_reuses_context_and_protects_old_step_across_recreation(tmp_path):
    from app.cad import build_geometry
    project = loft_build_project()
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    first_keys = build_loft_source_keys(first)
    first_step = (tmp_path / "first" / "model.step").read_bytes()
    assert first_keys
    project["current_version"] = 2
    repeated = build_geometry(project, tmp_path / "repeated")
    assert repeated["status"] == "success", repeated["diagnostics"]
    assert repeated["recomputed_feature_ids"] == []
    assert build_loft_source_keys(repeated) == first_keys
    project["current_version"] = 3
    project["sketches"] = loft_build_project(height=13, growth=1)["sketches"]
    resized = build_geometry(project, tmp_path / "resized")
    assert resized["status"] == "success", resized["diagnostics"]
    assert "block" in resized["recomputed_feature_ids"]
    assert build_loft_source_keys(resized) == first_keys
    resized_path = tmp_path / "resized" / "model.step"
    resized_step = resized_path.read_bytes()
    actual = cq.importers.importStep(str(resized_path)).val()
    assert actual.isValid() and len(actual.Solids()) == 1
    _, legacy, _, _ = product_loft(3, height=13, growth=1, generation=GENERATIONS)
    baseline = restored_step(legacy, tmp_path / "resized-legacy.step")
    assert abs(actual.cut(baseline).Volume()) < 1e-6 and abs(baseline.cut(actual).Volume()) < 1e-6
    project["current_version"] = 4
    project["features"][0]["created_at"] = "2026-11-04T02:00:00Z"
    recreated_feature = build_geometry(project, tmp_path / "recreated-feature")
    assert recreated_feature["status"] == "success", recreated_feature["diagnostics"]
    assert "block" in recreated_feature["recomputed_feature_ids"]
    feature_keys = build_loft_source_keys(recreated_feature)
    assert feature_keys and feature_keys.isdisjoint(first_keys)
    project["current_version"] = 5
    project["sketches"][1]["created_at"] = "2026-11-04T03:00:00Z"
    recreated_middle = build_geometry(project, tmp_path / "recreated-middle")
    assert recreated_middle["status"] == "success", recreated_middle["diagnostics"]
    assert "block" in recreated_middle["recomputed_feature_ids"]
    middle_keys = build_loft_source_keys(recreated_middle)
    assert feature_keys - middle_keys
    for role, index in (("start", 0), ("end", 2)):
        key = topology.source_key("loft", "block", f"section{index}",
                                  [project["features"][0]["created_at"], GENERATIONS[index + 1]], "cap", role)
        assert key in feature_keys and key in middle_keys
    newest = cq.importers.importStep(str(tmp_path / "recreated-middle" / "model.step")).val()
    assert newest.isValid() and len(newest.Solids()) == 1
    assert abs(newest.cut(baseline).Volume()) < 1e-6 and abs(baseline.cut(newest).Volume()) < 1e-6
    assert (tmp_path / "first" / "model.step").read_bytes() == first_step
    assert resized_path.read_bytes() == resized_step
