"""Standard-reader regression for finite welded-loft STEP representations."""

import cadquery as cq
from hashlib import sha256
from pathlib import Path
import pytest
from OCP.BRep import BRep_Tool
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.StepShape import StepShape_ConnectedFaceSet

from app import cad, step_export, topology
from app.cad import _edge_topology_signature, _face_topology_signature
from app.domain import Project
from app.drawing import _step_brep_fingerprints
from app.step_export import write_step
from test_p93_sweep_loft_sources import multi_sections, primitive
from test_solver_weld_loft_guards import inputs_unchanged, make, raw_state
from test_solver_weld_loft_topology import legacy


@pytest.mark.parametrize('count', [3, 4])
def test_finite_loft_step_preserves_vertices_material_and_fingerprints(count, tmp_path):
    shape = primitive(multi_sections(count, plane='YZ' if count == 4 else 'XY', origin=(3, -4, 5)), True)
    before = tmp_path / 'before.brep'
    after = tmp_path / 'after.brep'
    shape.exportBrep(str(before))
    path = tmp_path / 'model.step'
    write_step(shape, path, required_parts=[shape])
    shape.exportBrep(str(after))
    assert before.read_bytes() == after.read_bytes()
    reader = STEPControl_Reader()
    assert reader.ReadFile(str(path)) == IFSelect_RetDone
    assert reader.TransferRoots() == 1
    saved = cq.Shape.cast(reader.OneShape())
    saved.exportBrep(str(tmp_path / 'saved.brep'))
    assert saved.isValid() and len(saved.Solids()) == 1
    assert sorted(BRep_Tool.Pnt_s(v.wrapped).Coord() for v in saved.Vertices()) == sorted(
        BRep_Tool.Pnt_s(v.wrapped).Coord() for v in shape.Vertices())
    assert abs(topology.volume(saved) - topology.volume(shape)) <= 1e-8
    assert cad._same_loft_material(saved, shape)
    fingerprints = {sha256(_edge_topology_signature(edge)[0].encode()).hexdigest() for edge in shape.Edges()}
    assert all(sum(fingerprint in _step_brep_fingerprints(candidate, 'edge') for candidate in saved.Edges()) == 1
               for fingerprint in fingerprints)
    assert all(sum(sha256(_face_topology_signature(face)[0].encode()).hexdigest() in
                   _step_brep_fingerprints(candidate, 'face', fingerprints) for candidate in saved.Faces()) == 1
               for face in shape.Faces())
    shape.exportBrep(str(after))
    assert before.read_bytes() == after.read_bytes()


def test_non_loft_step_uses_existing_exporter(tmp_path):
    shape = cq.Solid.makeBox(10, 8, 4)
    path = tmp_path / 'box.step'
    write_step(shape, path)
    saved = cq.importers.importStep(str(path)).val()
    assert saved.isValid() and abs(topology.volume(saved) - 320) < 1e-9


@pytest.mark.parametrize("count", [3, 4])
@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
def test_native_plan_is_read_only_and_public_finite_sources_use_it(count, ruled, monkeypatch, tmp_path):
    items = multi_sections(count)
    before = raw_state(items)
    expected = legacy(items, ruled)
    monkeypatch.setattr(step_export, "STEPControl_Writer", lambda: pytest.fail("qualification must not transfer"))
    step_export.native_plan(primitive(items, ruled))
    shape = make(items, ruled)
    assert getattr(shape, "_requires_finite_loft_step", False) and topology.entries(shape)
    shape.exportBrep(str(tmp_path / "before.brep"))
    plan = step_export.native_plan(shape)
    assert len(plan["direct"]) == (count - 1 if ruled else 1)
    assert len(plan["members"]) == (16 * count - 6 if ruled else 26)
    assert len(plan["charts"]) == (0 if ruled else 1)
    assert cad._same_loft_material(shape, expected)
    shape.exportBrep(str(tmp_path / "after.brep"))
    assert (tmp_path / "before.brep").read_bytes() == (tmp_path / "after.brep").read_bytes()
    assert inputs_unchanged(items, before)


@pytest.mark.parametrize("reason", ["native_missing", "unsupported_plan"])
@pytest.mark.parametrize("ruled", [False, True], ids=["smooth", "ruled"])
def test_new_multi_sources_keep_legacy_when_qualification_is_unavailable(reason, ruled, monkeypatch):
    items = multi_sections(3)
    expected, before = legacy(items, ruled), raw_state(items)
    if reason == "native_missing":
        monkeypatch.setattr(topology, "_native_offset_history", None)
    elif reason == "unsupported_plan":
        def unsupported(shape):
            raise ValueError("outside native family")
        monkeypatch.setattr(step_export, "native_plan", unsupported)
    shape = make(items, ruled)
    assert not topology.entries(shape) and not getattr(shape, "_requires_finite_loft_step", False)
    assert cad._same_loft_material(shape, expected) and inputs_unchanged(items, before)


def test_undeclared_spline_uses_existing_export_without_native_plan(monkeypatch, tmp_path):
    shape = primitive(multi_sections(3), False)
    monkeypatch.setattr(step_export, "native_plan", lambda shape: pytest.fail("undeclared spline must keep old export"))
    monkeypatch.setattr(topology, "_native_offset_history", None)
    path = tmp_path / "ordinary.step"
    write_step(shape, path)
    reader = STEPControl_Reader()
    assert reader.ReadFile(str(path)) == IFSelect_RetDone


def test_smooth_native_plan_is_qualified_without_transfer(monkeypatch, tmp_path):
    shape = primitive(multi_sections(3), False)
    shape.exportBrep(str(tmp_path / "before.brep"))
    monkeypatch.setattr(step_export, "STEPControl_Writer", lambda: pytest.fail("qualification must not transfer"))
    assert len(step_export.native_plan(shape)["charts"]) == 1
    shape.exportBrep(str(tmp_path / "after.brep"))
    assert (tmp_path / "before.brep").read_bytes() == (tmp_path / "after.brep").read_bytes()


@pytest.mark.parametrize("failure", ["missing_native", "bad_mapping", "foreign_copy"])
def test_required_loft_cannot_silently_fall_back(failure, monkeypatch, tmp_path):
    shape = primitive(multi_sections(3), True)
    required = shape.copy() if failure == "foreign_copy" else shape
    if failure == "missing_native":
        monkeypatch.setattr(topology, "_native_offset_history", None)
    elif failure == "bad_mapping":
        monkeypatch.setattr(topology._native_offset_history, "step_entity_ids", lambda writer, shapes: [1] * len(shapes))
    path = tmp_path / "must-not-write.step"
    shape.exportBrep(str(tmp_path / "before.brep"))
    with pytest.raises(ValueError, match={"missing_native": "fixed native", "bad_mapping": "complete and unique", "foreign_copy": "unique member"}[failure]):
        write_step(shape, path, required_parts=[required])
    assert not path.exists()
    shape.exportBrep(str(tmp_path / "after.brep"))
    assert (tmp_path / "before.brep").read_bytes() == (tmp_path / "after.brep").read_bytes()


def test_writer_first_attached_face_must_match_native_plan(monkeypatch, tmp_path):
    shape = primitive(multi_sections(3), True)
    native = topology._native_offset_history.step_entity_ids
    changed = []
    def reversed_shell(writer, members):
        result = native(writer, members)
        model = writer.Model()
        shells = [model.Value(i) for i in range(1, model.NbEntities() + 1)
                  if isinstance(model.Value(i), StepShape_ConnectedFaceSet)]
        assert len(shells) == 1
        values = shells[0].CfsFaces()
        faces = [values.Value(i) for i in range(values.Lower(), values.Upper() + 1)]
        for i, face in enumerate(reversed(faces), values.Lower()):
            values.SetValue(i, face)
        changed.append(True)
        return result
    monkeypatch.setattr(topology._native_offset_history, "step_entity_ids", reversed_shell)
    path = tmp_path / "reordered.step"
    with pytest.raises(ValueError, match="first attached face"):
        write_step(shape, path, required_parts=[shape])
    assert changed == [True] and not path.exists()


@pytest.mark.parametrize("required_ordinary", [False, True], ids=["loft-only", "mixed-required"])
def test_required_part_in_real_compound_keeps_all_material(required_ordinary, tmp_path):
    shape = primitive(multi_sections(3), True)
    ordinary = cq.Solid.makeBox(2, 3, 4, cq.Vector(30, 0, 0))
    compound = cq.Compound.makeCompound([shape, ordinary])
    compound.exportBrep(str(tmp_path / "before.brep"))
    path = tmp_path / "assembly.step"
    write_step(compound, path, required_parts=[shape, ordinary] if required_ordinary else [shape])
    actual = cq.importers.importStep(str(path)).val()
    assert actual.isValid() and len(actual.Solids()) == 2
    assert sorted(BRep_Tool.Pnt_s(v.wrapped).Coord() for v in actual.Vertices()) == sorted(
        BRep_Tool.Pnt_s(v.wrapped).Coord() for v in compound.Vertices())
    assert cad._same_loft_material(actual, compound)
    compound.exportBrep(str(tmp_path / "after.brep"))
    assert (tmp_path / "before.brep").read_bytes() == (tmp_path / "after.brep").read_bytes()


def test_consumed_loft_without_noncoincident_edges_needs_no_special_writer(monkeypatch, tmp_path):
    shape = cq.Solid.makeBox(2, 3, 4)
    monkeypatch.setattr(topology, "_native_offset_history", None)
    path = tmp_path / "consumed.step"
    write_step(shape, path, required_parts=[shape])
    assert cq.importers.importStep(str(path)).val().isValid()


def placed_loft_project():
    items = multi_sections(3)
    project = Project(name="Finite loft exports", template_id="blank").model_dump(mode="json")
    project["sketches"] = [{**item[3], "origin": item[2]} for item in items]
    project["features"] = [{"feature_id": "loft", "name": "Loft", "type": "loft", "depends_on": [],
        "parameters": {"section_sketch_ids": [item[3]["sketch_id"] for item in items], "ruled": True}}]
    project["part_definitions"] = [{"definition_id": "loft", "name": "Loft", "kind": "manufactured",
        "source_part_id": "loft", "source_feature_ids": ["loft"], "datums": [],
        "manufacturing": {"process": "cnc"}}]
    project["instances"] = [{"instance_id": name, "definition_id": "loft", "name": name,
        "pose": {"translation_mm": translation, "rotation_xyzw": [0, 0, 0, 1]}}
        for name, translation in (("first", [0, 0, 0]), ("placed", [20, -4, 5]))]
    return project


@pytest.mark.parametrize("count", [1, 2], ids=["placed", "two-instances"])
def test_required_loft_reaches_placed_compound_cnc_and_static_exports(count, monkeypatch, tmp_path):
    check_required_loft_exports(placed_loft_project(), count, monkeypatch, tmp_path)


@pytest.mark.parametrize("count", [1, 2], ids=["placed", "two-instances"])
@pytest.mark.parametrize("rotated", [False, True], ids=["translated", "rotated"])
def test_smooth_required_loft_reaches_world_compound_cnc_and_static_exports(count, rotated, monkeypatch, tmp_path):
    project = placed_loft_project()
    project["features"][0]["parameters"]["ruled"] = False
    if rotated:
        import math
        project["instances"][-1]["pose"]["rotation_xyzw"] = [0, 0, math.sin(math.pi / 8), math.cos(math.pi / 8)]
    check_required_loft_exports(project, count, monkeypatch, tmp_path)


def check_required_loft_exports(project, count, monkeypatch, tmp_path):
    project["instances"] = project["instances"][-count:]
    original_write, original_import = step_export.write_step, cq.importers.importStep
    pending, checked = {}, []

    def write(shape, path, *, required_parts=()):
        assert len(required_parts) == (count if path.name == "model.step" else 1)
        before, after = tmp_path / "before-export.brep", tmp_path / "after-export.brep"
        shape.exportBrep(str(before))
        shape.exportBrep(str(tmp_path / (path.name + "-original-world.brep")))
        original_write(shape, path, required_parts=required_parts)
        shape.exportBrep(str(after))
        assert before.read_bytes() == after.read_bytes()
        pending[str(path)] = shape

    def read(path, *args, **kwargs):
        result = original_import(path, *args, **kwargs)
        source, actual = pending.pop(str(path)), result.val()
        actual.exportBrep(str(tmp_path / (Path(path).name + "-saved-world.brep")))
        assert actual.isValid() and len(actual.Solids()) == len(source.Solids())
        assert sorted(BRep_Tool.Pnt_s(v.wrapped).Coord() for v in actual.Vertices()) == sorted(
            BRep_Tool.Pnt_s(v.wrapped).Coord() for v in source.Vertices())
        assert cad._same_loft_material(actual, source)
        checked.append(Path(path).name)
        return result

    monkeypatch.setattr(step_export, "write_step", write)
    monkeypatch.setattr(cq.importers, "importStep", read)
    result = cad.build_geometry(project, tmp_path)
    assert result["status"] == "success", result["diagnostics"]
    assert result["exact"]["solid_count"] == count
    assert len(result["part_cnc_exports"]) == count
    for row in result["part_cnc_exports"]:
        content = (tmp_path / row["file_name"]).read_bytes()
        assert row["design_version"] == project["current_version"]
        assert row["size"] == len(content) and row["sha256"] == sha256(content).hexdigest()
    selected = cad.build_geometry(project, tmp_path, mesh_instance_id="placed")
    assert selected["status"] == "success", selected["diagnostics"]
    assert selected["mesh_source"]["instance_id"] == "placed"
    assert selected["mesh_source"]["sha256"] == sha256((tmp_path / "static-part.step").read_bytes()).hexdigest()
    assert checked == ["model.step", *[f"part-cnc-{item['instance_id']}.step" for item in project["instances"]], "static-part.step"]
    assert not pending


@pytest.mark.parametrize("failure", ["missing", "foreign"])
def test_placed_step_rejects_unproven_transform_history(failure, monkeypatch, tmp_path):
    shape = primitive(multi_sections(3), True).moved(cq.Location(cq.Vector(20, -4, 5)))
    shape.exportBrep(str(tmp_path / "before.brep"))
    actual_transform = step_export.BRepBuilderAPI_Transform

    class DamagedTransform:
        def __init__(self, *args):
            self.actual = actual_transform(*args)

        def Shape(self):
            return self.actual.Shape()

        def ModifiedShape(self, member):
            if cq.Shape.cast(member).ShapeType() == "Vertex":
                from OCP.TopoDS import TopoDS_Shape
                return TopoDS_Shape() if failure == "missing" else cq.Vertex.makeVertex(100, 100, 100).wrapped
            return self.actual.ModifiedShape(member)

    monkeypatch.setattr(step_export, "BRepBuilderAPI_Transform", DamagedTransform)
    path = tmp_path / "refused.step"
    with pytest.raises(ValueError, match="unique formal transform member"):
        write_step(shape, path, required_parts=[shape])
    assert not path.exists()
    shape.exportBrep(str(tmp_path / "after.brep"))
    assert (tmp_path / "before.brep").read_bytes() == (tmp_path / "after.brep").read_bytes()


def test_baked_step_serializer_handles_binary64_limits_without_buffer_overflow(tmp_path):
    import sys
    from app.step_chart import _step_value
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.StepGeom import StepGeom_CartesianPoint
    from OCP.TCollection import TCollection_HAsciiString
    values = [0., -0., 1e-99, -1e-99, 1e99, -1e99, 5e-324, -5e-324,
              sys.float_info.max, -sys.float_info.max, 7.999999750000001]
    writer = STEPControl_Writer()
    assert writer.Transfer(cq.Solid.makeBox(1, 2, 3).wrapped, STEPControl_AsIs) == IFSelect_RetDone
    ids = []
    for value in values:
        point = StepGeom_CartesianPoint()
        point.Init3D(TCollection_HAsciiString("limit"), value, 0., 0.)
        writer.Model().AddWithRefs(point)
        ids.append(writer.Model().Number(point))
    path = tmp_path / "limits.step"
    step_export._write_baked_step(writer, path)
    reader = STEPControl_Reader()
    assert reader.ReadFile(str(path)) == IFSelect_RetDone
    model = reader.StepModel()
    points = [model.Value(i) for i in range(1, model.NbEntities() + 1)
              if isinstance(model.Value(i), StepGeom_CartesianPoint) and model.Value(i).Name().ToCString() == "limit"]
    assert len(points) == len(values)
    for point, value in zip(points, values):
        import math
        precision = ".16E" if 1e-99 <= abs(value) < 1e99 else ".15E"
        parsed = float(format(value, precision))
        assert point.CoordinatesValue(1) == parsed
        if math.isfinite(parsed):
            assert point.CoordinatesValue(1) == float(_step_value(value, real_format="bounded-17")[0])
        if value == 0:
            assert math.copysign(1., point.CoordinatesValue(1)) == math.copysign(1., value)


@pytest.mark.parametrize("static", [False, True], ids=["model", "static"])
def test_split_loft_cannot_drop_required_step_failure(static, monkeypatch, tmp_path):
    project = placed_loft_project()
    project["part_definitions"], project["instances"] = [], []
    project["sketches"].append({"sketch_id": "cutter", "name": "Split slab", "plane": "XY", "origin": [0, 0, 4],
        "entities": [{"entity_id": "circle", "type": "circle", "center": [0, 0], "radius": 30}], "constraints": []})
    project["features"].extend([
        {"feature_id": "cutter", "name": "Split slab", "type": "extrude", "depends_on": [],
         "parameters": {"sketch_id": "cutter", "length": 1, "reverse": False}},
        {"feature_id": "split", "name": "Split", "type": "boolean", "depends_on": ["loft", "cutter"],
         "parameters": {"operation": "split", "target_feature_id": "loft", "tool_feature_id": "cutter"}},
    ])
    called = []
    def reject(shape, path, *, required_parts=()):
        assert len(required_parts) == (1 if static else 2)
        assert len(shape.Solids()) == len(required_parts)
        called.append(path.name)
        raise ValueError("required STEP proof is unavailable")
    monkeypatch.setattr(step_export, "write_step", reject)
    output = tmp_path / ("static-part.step" if static else "model.step")
    output.write_bytes(b"previous valid artifact")
    result = cad.build_geometry(project, tmp_path,
        mesh_instance_id=cad._split_part_id("split", 0) if static else None)
    assert result["status"] == "geometry_failure"
    assert "required STEP proof is unavailable" in str(result["diagnostics"])
    assert called == [output.name] and output.read_bytes() == b"previous valid artifact"
