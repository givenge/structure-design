"""Implementation probes anchor canonical sweep material to the original public STEP recipe."""

import io
import json
from types import SimpleNamespace

import cadquery as cq
import pytest
from OCP.IFSelect import IFSelect_RetDone, IFSelect_RetError
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer

from app import cad, topology
from test_coincident_sketch_topology import SURVIVING, solved
from test_solver_weld_loft_guards import inputs_unchanged, raw_state
from test_solver_weld_references import public_case
from test_solver_weld_sweep_topology import VARIANTS, legacy, material_record, native_sweep_history, sweep_items


def canonical_step(shape):
    if not shape.isValid() or len(shape.Solids()) != 1:
        raise ValueError("canonical material requires one valid original solid")
    stream = io.BytesIO()
    writer = STEPControl_Writer()
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)
    Interface_Static.SetIVal_s("write.precision.mode", 0)
    Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    if writer.Transfer(shape.wrapped, STEPControl_AsIs) != IFSelect_RetDone or writer.WriteStream(stream) != IFSelect_RetDone:
        raise ValueError("canonical STEP write failed")
    reader = STEPControl_Reader()
    stream.seek(0)
    if reader.ReadStream("canonical-mm", stream) != IFSelect_RetDone or reader.TransferRoots() != 1:
        raise ValueError("canonical STEP read failed")
    result = cq.Shape.cast(reader.OneShape())
    if not result.isValid() or len(result.Solids()) != 1:
        raise ValueError("canonical STEP is not one valid solid")
    return result, stream.getvalue()


def differences(first, second):
    return [first.cut(second).Volume(), second.cut(first).Volume()]


def trimmed_open_path_sweep(items):
    profile, path = items
    assert len(path[4]) == 2 and all(edge.geomType() == "LINE" for edge in path[4].values())
    assert not path[1][0].IsClosed()
    contributors = {}
    wire, actual_path = topology._loft_profile_wire(
        path[4], cad._plane_for_sketch(path[0], path[2]).location,
        solver_wire=path[1][0], vertex_contributors=contributors, closed=False)
    assert len(wire.Vertices()) == 3 and sorted(map(len, contributors.values())) == [1, 1, 2]
    assert sum(sum(vertex in edge.Vertices() for edge in wire.Edges()) == 1 for vertex in wire.Vertices()) == 2
    face, actual_profile = topology._profile_face(
        profile[4], cad._plane_for_sketch(profile[0], profile[2]).location, copy_inputs=True)
    assert not face.innerWires() and set(actual_profile) == set(SURVIVING)
    operation = topology.BRepOffsetAPI_MakePipeShell(wire.wrapped)
    operation.SetMode(False)
    operation.SetTransitionMode(topology.BRepBuilderAPI_TransitionMode.BRepBuilderAPI_Transformed)
    operation.Add(face.outerWire().wrapped, False, False)
    operation.Build()
    operation.MakeSolid()
    return cq.Shape.cast(operation.Shape()), actual_profile, actual_path, contributors, operation


@pytest.mark.parametrize("dimensions", VARIANTS)
@pytest.mark.parametrize("public_case", ["sweep"], indirect=True)
def test_trimmed_open_two_line_path_keeps_material_and_four_joint_edges(public_case, dimensions, tmp_path):
    _, _, report, evidence = public_case
    items = sweep_items(*dimensions)
    before = raw_state(items)
    expected = legacy(items)
    shape, profile, path, contributors, operation = trimmed_open_path_sweep(items)
    material = material_record(shape, expected, tmp_path)
    restored = cq.importers.importStep(str(tmp_path / "candidate.step")).val()
    joint = next(vertex for vertex, originals in contributors.items() if len(originals) == 2)
    station = {cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(joint.wrapped))}
    joint_edges = 0
    for entity, edge in profile.items():
        faces = {cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(edge.wrapped))
                 if cq.Shape.cast(item).ShapeType() == "Face"}
        for path_entity, path_edge in path.items():
            matches = faces & {cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(path_edge.wrapped))
                               if cq.Shape.cast(item).ShapeType() == "Face"}
            assert len(matches) == 1
        matches = station & {boundary for face in faces for boundary in face.Edges()} & set(shape.Edges())
        assert len(matches) == 1
        joint_edges += 1
    public_differences = None
    if dimensions == VARIANTS[0]:
        public_differences = [differences(restored, cq.importers.importStep(str(evidence / f"{name}.step")).val())
                              for name in ("product", "legacy")]
    unchanged = inputs_unchanged(items, before)
    (tmp_path / "trim-descriptors.json").write_text(json.dumps({
        **material, "original_public_material": report["material"], "original_public_STEP_differences_mm3": public_differences,
        "raw_inputs_unchanged": unchanged, "joint_contributors": 2, "actual_joint_station_edges": joint_edges,
        "actual_closed_false_helper": True,
    }, indent=2) + "\n")
    assert unchanged and joint_edges == 4
    if public_differences is not None:
        assert max(number for pair in public_differences for number in pair) < cad.EPS


@pytest.mark.parametrize("public_case", ["sweep"], indirect=True)
def test_actual_original_sweep_canonical_material_methods_and_same_volume_translation(public_case, tmp_path):
    _, project, report, evidence = public_case
    items = [solved(raw, raw.get("origin", [0, 0, 0])) for raw in project["sketches"]]
    before = raw_state(items)
    original = legacy(items)
    candidate, *_ = native_sweep_history(items)
    canonical, data = canonical_step(original)
    product_reference = cad._sweep_material_reference(original)
    assert max(differences(canonical, product_reference)) < cad.EPS
    (tmp_path / "canonical-memory.step").write_bytes(data)
    actual_steps = [cq.importers.importStep(str(evidence / f"{name}.step")).val() for name in ("product", "legacy")]
    records = []
    for method, value in (("copy-clean", original.copy().clean()), ("in-memory-STEP", canonical)):
        pairs = [differences(candidate, value), *[differences(value, step) for step in actual_steps]]
        records.append({"method": method, "valid": value.isValid(), "solid_count": len(value.Solids()),
                        "face_count": len(value.Faces()), "volume_mm3": value.Volume(),
                        "candidate_and_original_public_STEP_differences_mm3": pairs,
                        "eligible_material_reference": max(number for pair in pairs for number in pair) < cad.EPS})
    shifted = candidate.moved(cq.Location((0.25, 0, 0)))
    assert shifted.Volume() == pytest.approx(candidate.Volume())
    translation_difference = differences(shifted, canonical)
    unchanged = inputs_unchanged(items, before)
    (tmp_path / "canonical-methods.json").write_text(json.dumps({
        "original_public_material": report["material"], "methods": records,
        "same_volume_translation_difference_mm3": translation_difference,
        "product_reference_to_original_STEP_differences_mm3": [differences(product_reference, value) for value in actual_steps],
        "raw_inputs_unchanged": unchanged,
    }, indent=2) + "\n")
    assert unchanged
    assert records[1]["eligible_material_reference"]
    assert min(translation_difference) > cad.EPS


def make_sweep(items):
    return cad._make_feature({"type": "sweep", "feature_id": "weld-sweep", "created_at": "feature-stamp"},
                             {"profile_sketch_id": "profile", "path_sketch_id": "path"},
                             {"length": 1, "width": 1, "height": 1, "wall_thickness": 0, "floor_thickness": 0},
                             dict(zip(("profile", "path"), items)), [], [], [])


@pytest.mark.parametrize("dimensions", VARIANTS)
def test_product_open_sweep_line_trim_keeps_all_fourteen_step_sources(dimensions, tmp_path):
    items = sweep_items(*dimensions)
    before = raw_state(items)
    shape = make_sweep(items)
    assert shape.isValid() and len(shape.Solids()) == 1
    cq.exporters.export(shape, str(tmp_path / "product.step"))
    restored = cq.importers.importStep(str(tmp_path / "product.step")).val()
    expected = cad._sweep_material_reference(legacy(items))
    assert max(differences(restored, expected)) < cad.EPS

    profile, path = items
    _, authors = topology._profile_face(profile[4], cad._plane_for_sketch(profile[0], profile[2]).location,
                                         copy_inputs=True)
    origin = ["sweep", "weld-sweep", "profile", "path",
              ["feature-stamp", profile[3]["created_at"], path[3]["created_at"]]]
    path_ids = sorted(entity["entity_id"] for entity in path[3]["entities"])
    sources = [("face", topology.source_key(*origin, "cap", role), "unique")
               for role in ("start", "end")]
    for entity_id in sorted(authors):
        sources.extend(("face", topology.source_key(*origin, "entity", entity_id, "path", path_id, "side"), "unique")
                       for path_id in path_ids)
        sources.append(("edge", topology.source_key(*origin, "entity", entity_id, "path_vertex", path_ids), "ambiguous"))

    for kind, key, status in sources:
        members = shape.Faces() if kind == "face" else shape.Edges()
        matches = [item for item in members if key in topology.entries(shape).get(item, ((), False))[0]]
        assert len(matches) == 1 and topology.describe(shape, matches[0])["source_status"] == status
        signature = cad._face_topology_signature if kind == "face" else cad._edge_topology_signature
        assert sum(signature(item)[0] == signature(matches[0])[0]
                   for item in (restored.Faces() if kind == "face" else restored.Edges())) == 1
    assert inputs_unchanged(items, before)


def assert_fallback(items, before, expected, tmp_path, evidence):
    shape = make_sweep(items)
    assert shape.isValid() and len(shape.Solids()) == 1 and not topology.entries(shape)
    for name, value in (("fallback", shape), ("legacy", expected)):
        cq.exporters.export(value, str(tmp_path / f"{name}.step"))
    restored = [cq.importers.importStep(str(tmp_path / f"{name}.step")).val() for name in ("fallback", "legacy")]
    delta = differences(*restored)
    assert all(value.isValid() and len(value.Solids()) == 1 for value in restored) and max(delta) < cad.EPS
    unchanged = inputs_unchanged(items, before)
    (tmp_path / "sweep-guard-evidence.json").write_text(json.dumps({
        **evidence, "raw_inputs_unchanged": unchanged, "STEP_bidirectional_difference_mm3": delta,
        "fallback_STEP_volume_mm3": restored[0].Volume(), "legacy_STEP_volume_mm3": restored[1].Volume(),
        "source_count": 0,
    }, indent=2) + "\n")
    assert unchanged


@pytest.mark.parametrize("stage", ["write", "read"])
def test_real_canonical_step_status_failure_preserves_original_sweep(stage, monkeypatch, tmp_path):
    items = sweep_items()
    before, expected = raw_state(items), legacy(items)
    evidence = {"stage": f"canonical-{stage}", "real_status_calls": 0}
    if stage == "write":
        writer = STEPControl_Writer()

        def failed(*args):
            assert writer.WriteStream(*args) == IFSelect_RetDone
            evidence["real_status_calls"] += 1
            return IFSelect_RetError

        monkeypatch.setattr(cad, "STEPControl_Writer", lambda: SimpleNamespace(Transfer=writer.Transfer, WriteStream=failed))
    else:
        reader = STEPControl_Reader()

        def failed(*args):
            assert reader.ReadStream(*args) == IFSelect_RetDone
            evidence["real_status_calls"] += 1
            return IFSelect_RetError

        monkeypatch.setattr(cad, "STEPControl_Reader", lambda: SimpleNamespace(
            ReadStream=failed, TransferRoots=reader.TransferRoots, OneShape=reader.OneShape))
    assert_fallback(items, before, expected, tmp_path, evidence)
    assert evidence["real_status_calls"] == 1


@pytest.mark.parametrize("damage", ["missing", "foreign"])
def test_formal_open_path_copy_vertex_history_failure_preserves_original_sweep(damage, monkeypatch, tmp_path):
    items = sweep_items()
    before, expected = raw_state(items), legacy(items)
    copy_builder = topology.BRepBuilderAPI_Copy
    evidence = {"stage": "path-copy-history", "damage": damage, "actual_copy_calls": 0, "damaged_history_calls": 0}

    class DamagedCopy:
        def __init__(self, source, *args):
            self.actual = copy_builder(source, *args)
            self.wire = cq.Shape.cast(source).ShapeType() == "Wire"

        def Shape(self):
            shape = self.actual.Shape()
            if self.wire:
                assert cq.Shape.cast(shape).isValid()
                evidence["actual_copy_calls"] += 1
            return shape

        def Modified(self, source):
            modified = self.actual.Modified(source)
            if self.wire and cq.Shape.cast(source).ShapeType() == "Vertex":
                assert len(modified) == 1
                evidence["damaged_history_calls"] += 1
                return [] if damage == "missing" else [cq.Vertex.makeVertex(100, 100, 100).wrapped]
            return modified

    monkeypatch.setattr(topology, "BRepBuilderAPI_Copy", DamagedCopy)
    assert_fallback(items, before, expected, tmp_path, evidence)
    assert evidence["actual_copy_calls"] == 1 and evidence["damaged_history_calls"] == 1


@pytest.mark.parametrize("which", [0, 1], ids=["profile", "path"])
@pytest.mark.parametrize("drop_all", [False, True], ids=["missing-one", "missing-all"])
def test_missing_open_sweep_authors_preserve_original_recipe(which, drop_all, tmp_path):
    items = sweep_items()
    expected = legacy(items)
    authors = dict(items[which][4])
    if drop_all:
        authors.clear()
    else:
        del authors[next(iter(authors))]
    items[which] = (*items[which][:4], authors)
    before = raw_state(items)
    assert_fallback(items, before, expected, tmp_path, {"stage": "missing-authors", "which": which, "drop_all": drop_all})


def test_invalid_original_sweep_is_rejected_before_canonicalization(monkeypatch, tmp_path):
    items = sweep_items()
    before = raw_state(items)
    sweep = cq.Solid.sweep
    evidence = {"stage": "invalid-original", "real_legacy_calls": 0, "canonical_calls": 0}

    def invalid(*args, **kwargs):
        shape = sweep(*args, **kwargs)
        assert shape.isValid() and len(shape.Solids()) == 1
        evidence["real_legacy_calls"] += 1
        return shape.Faces()[0]

    def canonical(*args):
        evidence["canonical_calls"] += 1
        raise AssertionError("invalid original must not reach canonicalization")

    monkeypatch.setattr(cq.Solid, "sweep", staticmethod(invalid))
    monkeypatch.setattr(cad, "_sweep_material_reference", canonical)
    with pytest.raises(cad.GeometryFailure, match="invalid_solid"):
        make_sweep(items)
    unchanged = inputs_unchanged(items, before)
    (tmp_path / "sweep-guard-evidence.json").write_text(json.dumps({**evidence, "raw_inputs_unchanged": unchanged}, indent=2) + "\n")
    assert unchanged and evidence["real_legacy_calls"] == 1 and evidence["canonical_calls"] == 0
