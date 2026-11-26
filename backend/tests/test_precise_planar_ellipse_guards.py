"""Production copy guards and author-derived material, including real downstream consumers."""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import subprocess

import cadquery as cq
import pytest
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
from OCP.BRepLib import BRepLib
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism, BRepPrimAPI_MakeSphere
from OCP.BRepTools import BRepTools
from OCP.Geom import Geom_Plane
from OCP.Geom2d import Geom2d_Ellipse
from OCP.Interface import Interface_Static
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp
from OCP.TopLoc import TopLoc_Location
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.gp import gp_Ax2d, gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d, gp_Vec2d

from app import cad, topology
from app.domain import Project, SketchEllipse
from app.sketch_solver import solve_sketch


A, B = 8.00000004, 8.0


@pytest.fixture
def evidence(tmp_path, request):
    configured = os.environ.get("ELLIPSE_GUARD_EVIDENCE_DIR")
    directory = (Path(configured) / request.node.name) if configured else tmp_path
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def write_record(directory, name, value):
    (directory / name).write_text(json.dumps(value, indent=2) + "\n")


def brep_bytes(shape):
    stream = io.BytesIO()
    BRepTools.Write_s(shape.wrapped, stream)
    return stream.getvalue()


def native_edges(shape):
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape.wrapped, TopAbs_EDGE, mapping)
    return [cq.Shape.cast(mapping.FindKey(i)) for i in range(1, mapping.Extent() + 1)]


def raw_face(a=A, b=B, first=0, last=math.tau):
    edge = cq.Edge.makeEllipse(a, b, angle1=math.degrees(first), angle2=math.degrees(last))
    edges = [edge]
    if last - first < math.tau:
        edges.append(cq.Edge.makeLine(edge.endPoint(), edge.startPoint()))
    face = cq.Face(BRepBuilderAPI_MakeFace(cq.Wire.assembleEdges(edges).wrapped, True).Face())
    assert face.isValid()
    return face


def independent_face(a=A, b=B, center=(0, 0, 0), normal=(0, 0, 1), x=(1, 0, 0)):
    surface = Geom_Plane(gp_Ax3(gp_Pnt(*center), gp_Dir(*normal), gp_Dir(*x)))
    pcurve = Geom2d_Ellipse(gp_Ax2d(gp_Pnt2d(0, 0), gp_Dir2d(1, 0)), a, b)
    wire = cq.Wire.assembleEdges([cq.Edge(BRepBuilderAPI_MakeEdge(pcurve, surface).Edge())])
    assert BRepLib.BuildCurves3d_s(wire.wrapped)
    return cq.Face(BRepBuilderAPI_MakeFace(surface, wire.wrapped, True).Face())


def independent_prism(length=1, **kwargs):
    return cq.Shape.cast(BRepPrimAPI_MakePrism(independent_face(**kwargs).wrapped,
                                             cq.Vector(0, 0, length).wrapped, True).Shape())


def oblique_cylinder_cut(radius=8.0, height=20.0, slope=0.5, offset=10.0):
    cylinder = cq.Solid.makeCylinder(radius, height)
    plane = cq.Plane(origin=(0, 0, offset), xDir=(1, 0, 0), normal=(0, -slope, 1))
    cutter = cq.Workplane(plane).rect(100, 100).extrude(50).val()
    return cylinder.intersect(cutter)


def assert_pcurves(shape):
    count = 0
    for face in shape.Faces():
        if face.geomType() != "PLANE":
            continue
        surface = BRepAdaptor_Surface(face.wrapped)
        for edge in face.Edges():
            if edge.geomType() != "ELLIPSE":
                continue
            c3, c2 = BRepAdaptor_Curve(edge.wrapped), BRepAdaptor_Curve2d(edge.wrapped, face.wrapped)
            assert str(c2.GetType()).endswith("Ellipse")
            assert (c3.FirstParameter(), c3.LastParameter()) == (c2.FirstParameter(), c2.LastParameter())
            for i in range(65):
                t = c3.FirstParameter() + (c3.LastParameter() - c3.FirstParameter()) * i / 64
                uv = c2.Value(t)
                assert c3.Value(t).Distance(surface.Value(uv.X(), uv.Y())) <= 1e-9
            count += 1
    return count


def assert_material(shape, expected, independent, directory, name="material.json"):
    volume = topology.volume(shape)
    row = {"valid": shape.isValid(), "solid_count": len(shape.Solids()),
           "author_volume_mm3": expected, "actual_volume_mm3": volume,
           "default_volume_mm3": shape.Volume(), "signed_error_mm3": volume - expected,
           "bidirectional_difference_mm3": [topology.volume(shape.cut(independent)), topology.volume(independent.cut(shape))]}
    write_record(directory, name, row)
    assert row["valid"] and row["solid_count"] == len(independent.Solids())
    assert abs(row["signed_error_mm3"]) <= 1e-8
    assert max(row["bidirectional_difference_mm3"]) <= 1e-8
    assert_pcurves(shape)


@pytest.mark.parametrize("first,last", [(0, math.tau), (0, math.pi), (.4, 2.4)],
                         ids=["complete", "half", "offset-trim"])
@pytest.mark.parametrize("moved,reversed_face", [(False, False), (True, False), (True, True)],
                         ids=["identity", "located", "located-reversed"])
def test_production_repair_preserves_trim_location_orientation_and_sources(first, last, moved, reversed_face, evidence):
    source = raw_face(first=first, last=last)
    if moved:
        source = source.moved(cq.Location(cq.Vector(3, -4, 5), cq.Vector(1, 2, 3), 31))
    if reversed_face:
        source = cq.Shape.cast(source.wrapped.Reversed())
    source = topology.attach(source, {member: ({topology.source_key("author", member.ShapeType(), i)}, False)
        for i, member in enumerate(topology._native_copy_members(source))})
    before = brep_bytes(source)
    fixed, mapped = topology.precise_planar_ellipses(source)
    assert mapped and before == brep_bytes(source)
    assert set(mapped) == set(topology._native_copy_members(source))
    assert set(mapped.values()) == set(topology._native_copy_members(fixed))
    for parent, child in mapped.items():
        assert not any(child.wrapped.IsPartner(original.wrapped) for original in mapped)
        assert parent.wrapped.Orientation() == child.wrapped.Orientation()
        if parent.ShapeType() == "Edge":
            assert BRep_Tool.Tolerance_s(parent.wrapped) == BRep_Tool.Tolerance_s(child.wrapped)
            assert BRep_Tool.Range_s(parent.wrapped) == BRep_Tool.Range_s(child.wrapped)
        keys = topology.entries(source).get(parent)
        if keys:
            assert topology.entries(fixed)[child] == keys
    assert_pcurves(fixed)
    arc = next(edge for edge in fixed.Edges() if edge.geomType() == "ELLIPSE")
    curve = BRepAdaptor_Curve(arc.wrapped)
    assert (curve.FirstParameter(), curve.LastParameter()) == pytest.approx((first, last), abs=1e-14)
    expected = A * B * ((last - first) - math.sin(last - first)) / 2
    assert abs(abs(fixed.Area()) - expected) <= 1e-8
    second, second_map = topology.precise_planar_ellipses(fixed)
    assert second is fixed and not second_map
    write_record(evidence, "repair.json", {"range": [first, last], "area_error_mm2": abs(fixed.Area()) - expected,
        "member_count": len(mapped), "sources_preserved": True, "input_brep_unchanged": True})


@pytest.mark.parametrize("kind", ["correct-ellipse", "normal-ellipse", "circle", "sphere"])
def test_correct_supports_return_the_original_without_copy(monkeypatch, kind):
    source = {"correct-ellipse": independent_face(), "normal-ellipse": raw_face(10, 6), "circle": raw_face(8, 8),
              "sphere": cq.Shape.cast(BRepPrimAPI_MakeSphere(3).Shape())}[kind]
    if kind == "circle":
        source = cq.Face.makeFromWires(cq.Wire.assembleEdges([cq.Edge.makeCircle(8)]))
    before = brep_bytes(source)
    def forbidden_copy(*args):
        raise AssertionError("a correct support must not call Copy")
    monkeypatch.setattr(topology, "BRepBuilderAPI_Copy", forbidden_copy)
    fixed, mapped = topology.precise_planar_ellipses(source)
    assert fixed is source and not mapped and before == brep_bytes(source)


@pytest.mark.parametrize("fault", ["not-done", "missing", "duplicate", "generated", "unrelated", "wrong-kind",
    "shared", "shared-located", "shared-reversed", "curve-none", "new-curve", "curve-location", "range",
    "surface", "surface-location", "vertex", "orientation", "incidence"])
def test_native_copy_faults_refuse_without_touching_the_input(monkeypatch, fault, evidence):
    source = raw_face()
    if fault == "incidence":
        source = cq.Compound.makeCompound([source, raw_face().translate((0, 0, 2))])
    before = brep_bytes(source)
    target = source.Faces()[0]
    factory = topology.BRepBuilderAPI_Copy

    class FaultCopy:
        def __init__(self, *args):
            self.native = factory(*args)
            copied = cq.Shape.cast(self.native.Shape())
            self.output = copied
            edge = copied.Edges()[0]
            face = copied.Faces()[0]
            builder = BRep_Builder()
            tolerance = BRep_Tool.Tolerance_s(edge.wrapped)
            if fault.startswith("shared"):
                self.output = source
                if fault == "shared-located":
                    self.output = source.moved(cq.Location((1, 2, 3)))
                elif fault == "shared-reversed":
                    self.output = cq.Shape.cast(source.wrapped.Reversed())
            elif fault == "curve-none":
                builder.UpdateEdge(edge.wrapped, None, tolerance)
            elif fault in ("new-curve", "curve-location"):
                location = TopLoc_Location()
                curve = BRep_Tool.Curve_s(edge.wrapped, location, 0., 0.)
                if fault == "new-curve":
                    curve = curve.Copy()
                else:
                    location = cq.Location((1, 2, 3)).wrapped
                builder.UpdateEdge(edge.wrapped, curve, location, tolerance)
            elif fault == "range":
                first, last = BRep_Tool.Range_s(edge.wrapped)
                builder.Range(edge.wrapped, first, last - .01)
            elif fault in ("surface", "surface-location"):
                location = TopLoc_Location()
                surface = BRep_Tool.Surface_s(face.wrapped, location)
                if fault == "surface":
                    surface = surface.Copy()
                else:
                    location = cq.Location((0, 0, 1)).wrapped
                builder.UpdateFace(face.wrapped, surface, location, BRep_Tool.Tolerance_s(face.wrapped))
            elif fault == "vertex":
                vertex = copied.Vertices()[0]
                builder.UpdateVertex(vertex.wrapped, gp_Pnt(12, 3, 4), BRep_Tool.Tolerance_s(vertex.wrapped))
            elif fault == "orientation":
                self.output = cq.Shape.cast(copied.wrapped.Reversed())
            elif fault == "incidence":
                faces = copied.Faces()
                wires = [f.outerWire() for f in faces]
                for i, f in enumerate(faces):
                    f.wrapped.Free(True)
                    builder.Remove(f.wrapped, wires[i].wrapped)
                    builder.Add(f.wrapped, wires[1-i].wrapped)

        def __getattr__(self, name):
            return getattr(self.native, name)

        def IsDone(self):
            return fault != "not-done" and self.native.IsDone()

        def Shape(self):
            return self.output.wrapped

        def Modified(self, parent):
            if fault.startswith("shared"):
                if fault == "shared-located":
                    return [parent.Moved(cq.Location((1, 2, 3)).wrapped)]
                return [parent]
            values = list(self.native.Modified(parent))
            if cq.Shape.cast(parent).isSame(target):
                if fault == "missing": return []
                if fault == "duplicate": return values + values
                if fault == "unrelated": return [cq.Shape.cast(values[0]).copy().wrapped]
                if fault == "wrong-kind": return [cq.Shape.cast(self.native.Shape()).Edges()[0].wrapped]
            return values

        def Generated(self, parent):
            if fault == "generated" and cq.Shape.cast(parent).isSame(target):
                return list(self.native.Modified(parent))
            return self.native.Generated(parent)

    monkeypatch.setattr(topology, "BRepBuilderAPI_Copy", FaultCopy)
    with pytest.raises(ValueError) as rejected:
        topology.precise_planar_ellipses(source)
    assert before == brep_bytes(source)
    write_record(evidence, "refusal.json", {"fault": fault, "error": str(rejected.value),
                                          "input_brep_unchanged": True, "partial_output": False})


@pytest.mark.parametrize("fault", ["center", "axis", "pcurve-center", "pcurve-range", "tolerance"])
def test_support_and_post_update_faults_preserve_the_input(monkeypatch, fault, evidence):
    source = raw_face()
    if fault in ("center", "axis"):
        center, normal = ((0, 0, 2e-8), (0, 0, 1)) if fault == "center" else ((0, 0, 0), (0, 2e-9, 1))
        edge = cq.Edge.makeEllipse(10, 6, pnt=center, dir=normal)
        source = cq.Face(BRepBuilderAPI_MakeFace(Geom_Plane(gp_Ax3(gp_Pnt(), gp_Dir(0, 0, 1))),
            cq.Wire.assembleEdges([edge]).wrapped, True).Face())
        assert source.isValid()
    elif fault == "pcurve-center":
        factory = topology.Geom2d_Ellipse
        def shifted(*args):
            curve = factory(*args)
            curve.Translate(gp_Vec2d(2.5e-8, 0))
            return curve
        monkeypatch.setattr(topology, "Geom2d_Ellipse", shifted)
    else:
        factory = topology.BRep_Builder
        class FaultBuilder:
            def __init__(self): self.native = factory()
            def __getattr__(self, name): return getattr(self.native, name)
            def UpdateEdge(self, edge, curve, face, tolerance):
                self.native.UpdateEdge(edge, curve, face, tolerance + (1e-5 if fault == "tolerance" else 0))
            def Range(self, edge, face, first, last):
                self.native.Range(edge, face, first, last - (1e-4 if fault == "pcurve-range" else 0))
        monkeypatch.setattr(topology, "BRep_Builder", FaultBuilder)
    before = brep_bytes(source)
    with pytest.raises(ValueError) as rejected:
        topology.precise_planar_ellipses(source)
    assert before == brep_bytes(source)
    write_record(evidence, "refusal.json", {"fault": fault, "error": str(rejected.value), "input_brep_unchanged": True})


def test_hidden_null_sphere_edges_and_equal_radii_native_ellipses(evidence):
    sphere = cq.Shape.cast(BRepBuilderAPI_Copy(BRepPrimAPI_MakeSphere(3).Shape(), False, False).Shape())
    for edge in native_edges(sphere):
        if BRep_Tool.Degenerated_s(edge.wrapped):
            BRep_Builder().UpdateEdge(edge.wrapped, None, BRep_Tool.Tolerance_s(edge.wrapped))
    sphere = sphere.translate((30, -20, 5))
    assert len(native_edges(sphere)) > len(sphere.Edges())
    raw = cq.Shape.cast(BRepPrimAPI_MakePrism(raw_face().wrapped, cq.Vector(0, 0, 1).wrapped, True).Shape())
    mixed = cq.Compound.makeCompound([raw, sphere])
    before = brep_bytes(mixed)
    fixed, mapped = topology.precise_planar_ellipses(mixed)
    null_count = 0
    for old, child in mapped.items():
        if old.ShapeType() == "Edge" and BRep_Tool.Degenerated_s(old.wrapped):
            null_count += 1
            assert BRep_Tool.Curve_s(old.wrapped, TopLoc_Location(), 0., 0.) is None
            assert BRep_Tool.Curve_s(child.wrapped, TopLoc_Location(), 0., 0.) is None
            assert old.wrapped.Location().IsEqual(child.wrapped.Location())
            assert BRep_Tool.Range_s(old.wrapped) == BRep_Tool.Range_s(child.wrapped)
    assert null_count == 2 and before == brep_bytes(mixed)
    reference = cq.Compound.makeCompound([independent_prism(), cq.Shape.cast(BRepPrimAPI_MakeSphere(3).Shape()).translate((30, -20, 5))])
    assert_material(fixed, math.pi * A * B + 4 * math.pi * 3**3 / 3, reference, evidence)
    equal = raw_face(8, 8)
    assert equal.Edges()[0].geomType() == "ELLIPSE"
    repaired, equal_map = topology.precise_planar_ellipses(equal)
    assert equal_map and repaired.Edges()[0].geomType() == "ELLIPSE"
    assert_pcurves(repaired)
    step = evidence / "equal-radii.step"
    cq.exporters.export(cq.Shape.cast(BRepPrimAPI_MakePrism(repaired.wrapped, cq.Vector(0, 0, 1).wrapped, True).Shape()), str(step))
    transferred = cq.importers.importStep(str(step)).val()
    assert any(edge.geomType() == "ELLIPSE" for edge in transferred.Edges())
    final = cad._valid(transferred, "equal-radii")
    assert_material(final, math.pi * 64, independent_prism(a=8, b=8), evidence, "equal-radii-material.json")
    for a in (8, 8.0000000005, 8.000000001):
        with pytest.raises(ValueError):
            SketchEllipse(entity_id="e", type="ellipse", center=[0, 0], major_radius=a, minor_radius=8)


def test_cylindrical_ellipse_repair_preserves_material_sources_and_input(evidence):
    radius, height, offset = 8.0, 20.0, 10.0
    source = oblique_cylinder_cut(radius=radius, height=height, offset=offset)
    edge = next(edge for face in source.Faces() if face.geomType() == "CYLINDER"
                for edge in face.Edges() if edge.geomType() == "ELLIPSE")
    key = topology.source_key("cylinder-ellipse", "edge")
    topology.attach(source, {edge: (frozenset({key}), False)})
    before = brep_bytes(source)

    fixed, mapped = topology.precise_planar_ellipses(source)

    expected = math.pi * radius * radius * (height - offset)
    assert fixed.isValid() and len(fixed.Solids()) == 1
    assert topology.volume(fixed) == pytest.approx(expected, abs=1e-8)
    assert before == brep_bytes(source)
    assert mapped[edge] in fixed.Edges()
    assert topology.entries(fixed)[mapped[edge]][0] == frozenset({key})
    assert all(topology._cylindrical_ellipse_pcurve_matches(face, candidate)
               for face in fixed.Faces() if face.geomType() == "CYLINDER"
               for candidate in face.Edges() if candidate.geomType() == "ELLIPSE")
    write_record(evidence, "cylindrical-ellipse-repair.json", {
        "signed_volume_error_mm3": topology.volume(fixed) - expected,
        "copied_members": len(mapped), "source_identity_preserved": key in topology.entries(fixed)[mapped[edge]][0],
        "input_brep_unchanged": before == brep_bytes(source),
    })


def test_stepcaf_import_scopes_strict_options_and_recovers_cylindrical_ellipse(tmp_path):
    source = oblique_cylinder_cut()
    step_path = tmp_path / "oblique-cylinder.step"
    cq.exporters.export(source, str(step_path))
    original_step = step_path.read_bytes()
    STEPCAFControl_Reader()
    getters = {"read.precision.mode": ("int", Interface_Static.IVal_s),
               "read.precision.val": ("real", Interface_Static.RVal_s),
               "read.surfacecurve.mode": ("int", Interface_Static.IVal_s),
               "read.stepcaf.subshapes.name": ("int", Interface_Static.IVal_s),
               "xstep.cascade.unit": ("string", Interface_Static.CVal_s)}
    setters = {"int": Interface_Static.SetIVal_s, "real": Interface_Static.SetRVal_s,
               "string": Interface_Static.SetCVal_s}
    original = {name: (kind, getter(name)) for name, (kind, getter) in getters.items()}
    sentinels = {"read.precision.mode": 0, "read.precision.val": 1e-4,
                 "read.surfacecurve.mode": 0, "read.stepcaf.subshapes.name": 0,
                 "xstep.cascade.unit": "INCH"}
    try:
        for name, value in sentinels.items():
            assert setters[original[name][0]](name, value)
        assembly, units = cad._read_step_assembly(step_path, "MM")
        assert units == ["millimetre"]
        assert {name: getter(name) for name, (_, getter) in getters.items()} == sentinels
        nodes, shapes = cad._step_nodes(assembly, "oblique")
        repaired = next(iter(shapes.values()))
        expected = math.pi * 8**2 * 10
        assert len(nodes) == 2 and len(shapes) == 1
        assert repaired.isValid() and len(repaired.Solids()) == 1
        assert topology.volume(repaired) == pytest.approx(expected, abs=1e-8)
        assert original_step == step_path.read_bytes()
        assert any(topology._cylindrical_ellipse_pcurve_matches(face, edge)
                   for face in repaired.Faces() if face.geomType() == "CYLINDER"
                   for edge in face.Edges() if edge.geomType() == "ELLIPSE")
    finally:
        for name, (kind, value) in original.items():
            assert setters[kind](name, value)


def solved(sketch_id, center=(0, 0), plane="XY", origin=(0, 0, 0), line=False):
    entity = ({"entity_id": "path", "type": "line", "start": [0, 0], "end": [0, 1]} if line else
              {"entity_id": "ellipse", "type": "ellipse", "center": list(center), "major_radius": A,
               "minor_radius": B, "rotation_degrees": 0, "construction": False})
    raw = {"sketch_id": sketch_id, "name": sketch_id, "plane": plane, "origin": list(origin),
           "entities": [entity], "constraints": [], "created_at": "2026-11-08T00:00:00Z"}
    report, wires, authors = solve_sketch(raw, return_entity_edges=True)
    return report, wires, report["origin"], raw, authors


@pytest.mark.parametrize("kind", ["loft", "revolve", "sweep", "cut"])
def test_real_feature_valid_consumers_keep_author_material_and_sources(kind, evidence):
    sketch = solved("profile", center=(20, 0) if kind == "revolve" else (0, 0))
    sketches = {"profile": sketch}
    p = {"sketch_id": "profile", "length": 1, "reverse": False}
    expected, reference = math.pi * A * B, independent_prism()
    if kind == "loft":
        sketches["end"] = solved("end", origin=(0, 0, 1))
        p = {"section_sketch_ids": ["profile", "end"], "ruled": True}
    elif kind == "sweep":
        sketches["path"] = solved("path", plane="XZ", line=True)
        p = {"profile_sketch_id": "profile", "path_sketch_id": "path"}
    elif kind == "revolve":
        p = {"sketch_id": "profile", "axis": "y", "axis_position": 0, "angle_degrees": 30}
        expected *= 20 * math.radians(30)
        face = independent_face(center=(20, 0, 0))
        reference = cq.Solid.revolve(face.outerWire(), [], 30, cq.Vector(0, 0, 0), cq.Vector(0, 1, 0))
    feature = {"feature_id": "consumer", "type": kind, "created_at": "2026-11-08T00:00:00Z"}
    shell = {"length": 100, "width": 100, "height": 100, "wall_thickness": 2, "floor_thickness": 2}
    shape = cad._make_feature(feature, p, shell, sketches, [], [], [])
    assert_material(shape, expected, reference, evidence)
    assert topology.entries(shape)
    for member, (keys, _) in topology.entries(shape).items():
        assert member in topology._native_copy_members(shape) and keys
    if kind == "cut":
        stock = topology.translated(topology.box(30, 30, 1, "stock"), (-15, -15, 0))
        shape = cad._valid(topology.boolean(stock, shape, "cut", "hole"), "cut-result")
        expected = 900 - math.pi * A * B
        reference = cq.Solid.makeBox(30, 30, 1, cq.Vector(-15, -15, 0)).cut(independent_prism())
        assert_material(shape, expected, reference, evidence, "cut-result.json")
        assert topology.entries(shape)
    step = evidence / (kind + ".step")
    cq.exporters.export(shape, str(step))
    original = step.read_bytes()
    restored = cad._valid(cq.importers.importStep(str(step)).val(), kind + "-read")
    assert_material(restored, expected, reference, evidence, "step-material.json")
    assert step.read_bytes() == original
    if kind == "sweep":
        metadata = cad._export_cnc_part(shape, evidence, 7, "definition", "instance")
        path = evidence / metadata["file_name"]
        assert metadata["size"] == path.stat().st_size
        assert metadata["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        write_record(evidence, "cnc-metadata.json", metadata)
        final = cad._valid(cq.importers.importStep(str(path)).val(), "cnc-read")
        assert_material(final, expected, reference, evidence, "cnc-material.json")


def test_multisolid_step_epsilon_gate_uses_recovered_volume(monkeypatch, evidence):
    raw = cq.Shape.cast(BRepPrimAPI_MakePrism(raw_face().wrapped, cq.Vector(0, 0, 1).wrapped, True).Shape())
    accurate, _ = topology.precise_planar_ellipses(raw)
    assert raw.Volume() - accurate.Volume() > 1e-8
    threshold = (raw.Volume() + accurate.Volume()) / 2
    # Put the real before/after volumes on opposite sides of the configured gate.
    # A second, larger solid keeps the aggregate above the gate and tests the per-solid branch.
    compound = cq.Compound.makeCompound([raw, cq.Solid.makeBox(10, 10, 4).translate((30, 0, 0))])
    assembly = cq.Assembly(compound, name="two-solids")
    before = brep_bytes(compound)
    monkeypatch.setattr(cad, "EPS", threshold)
    with pytest.raises(cad.GeometryFailure, match="step_invalid_solid"):
        cad._step_nodes(assembly, "source")
    assert brep_bytes(compound) == before
    write_record(evidence, "epsilon.json", {"raw_solid_volume_mm3": raw.Volume(),
        "recovered_solid_volume_mm3": accurate.Volume(), "injected_threshold_mm3": threshold,
        "input_brep_unchanged": True, "per_solid_after_recovery_refusal": True})


def test_actual_selected_static_step_and_fresh_process_recovery(evidence):
    profile, path = solved("profile"), solved("path", plane="XZ", line=True)
    project = Project(name="Synthetic ellipse proof", template_id="blank").model_dump(mode="json")
    project.update(features=[{"feature_id": "sweep", "name": "sweep", "type": "sweep",
        "created_at": "2026-11-08T00:00:00Z", "depends_on": [],
        "parameters": {"profile_sketch_id": "profile", "path_sketch_id": "path"}}],
        sketches=[profile[3], path[3]])
    regular_dir = evidence / "regular"
    regular_dir.mkdir()
    regular = cad.build_geometry(project, regular_dir)
    write_record(evidence, "regular.json", regular)
    assert regular["status"] == "success", regular["diagnostics"]
    instance_id = next(part["part_id"] for part in regular["parts"] if part["kind"] == "manufactured")
    selected_dir = evidence / "selected"
    selected_dir.mkdir()
    result = cad.build_geometry(project, selected_dir, mesh_instance_id=instance_id)
    write_record(evidence, "selected.json", result)
    assert result["status"] == "success", result["diagnostics"]
    metadata = result["mesh_source"]
    assert metadata["design_version"] == project["current_version"]
    assert metadata["instance_id"] == instance_id
    step = selected_dir / metadata["file_name"]
    before = step.read_bytes()
    assert metadata["size"] == len(before)
    assert metadata["sha256"] == hashlib.sha256(before).hexdigest()
    shape = cad._valid(cq.importers.importStep(str(step)).val(), "selected-read")
    assert_material(shape, math.pi * A * B, independent_prism(), evidence, "selected-material.json")
    second_step = evidence / "second-transfer.step"
    cq.exporters.export(shape, str(second_step))
    fresh_test = evidence / "test_fresh_read.py"
    fresh_test.write_text('''import hashlib, json, math, os
from pathlib import Path
import cadquery as cq
from app import cad

def test_actual_second_transfer_in_fresh_process():
    path = Path(os.environ["ELLIPSE_FRESH_STEP"])
    before = path.read_bytes()
    raw = cq.importers.importStep(str(path)).val()
    repaired = cad._valid(raw, "fresh-second-read")
    expected = math.pi * 8.00000004 * 8
    row = {"raw_volume_mm3": raw.Volume(), "recovered_volume_mm3": repaired.Volume(),
           "author_volume_mm3": expected, "signed_error_mm3": repaired.Volume() - expected,
           "step_sha256": hashlib.sha256(before).hexdigest(), "valid": repaired.isValid()}
    (path.parent / "fresh-material.json").write_text(json.dumps(row, indent=2) + "\\n")
    assert repaired.isValid() and len(repaired.Solids()) == 1
    assert abs(repaired.Volume() - expected) <= 1e-8
    assert path.read_bytes() == before
''')
    argv = ["sh", "scripts/test-backend.sh", str(fresh_test), "--junitxml=" + str(evidence / "fresh-junit.xml")]
    environment = dict(os.environ, ELLIPSE_FRESH_STEP=str(second_step),
                       PYTHONPATH=os.pathsep.join(filter(None, (str(Path(__file__).resolve().parents[1]),
                                                                os.environ.get("PYTHONPATH", "")))))
    process = subprocess.run(argv, capture_output=True, text=True, env=environment, timeout=60)
    (evidence / "fresh.stdout.txt").write_text(process.stdout)
    (evidence / "fresh.stderr.txt").write_text(process.stderr)
    write_record(evidence, "fresh-process.json", {"argv": argv, "exit_code": process.returncode})
    assert process.returncode == 0, process.stdout + process.stderr
    assert step.read_bytes() == before


def test_tiny_imported_ellipse_end_cut_passes_epsilon_before_preview_failure(evidence):
    a, b, height, removed = .00010004, .0001, 100., 1.0001e-6
    depth = removed / (math.pi * a * b)
    source = independent_prism(length=height, a=a, b=b)
    source_step = evidence / "source.step"
    cq.exporters.export(source, str(source_step))
    original = source_step.read_bytes()
    inspection = cad.inspect_step(source_step, "source")
    node = next(node for node in inspection["nodes"] if node["source_has_geometry"])
    raw = {"sketch_id": "end", "name": "end", "plane": "XY", "origin": [0, 0, height],
           "entities": [{"entity_id": "edge" + str(i), "type": "line", "start": list(start), "end": list(end)}
               for i, (start, end) in enumerate(zip([(-.005,-.005),(.005,-.005),(.005,.005),(-.005,.005)],
                                                   [(.005,-.005),(.005,.005),(-.005,.005),(-.005,-.005)]))],
           "constraints": [], "created_at": "2026-11-08T00:00:00Z"}
    report, wires, authors = solve_sketch(raw, return_entity_edges=True)
    feature = {"feature_id": "end-cut", "name": "end-cut", "type": "cut", "target_definition_id": "rod",
               "depends_on": [], "created_at": "2026-11-08T00:00:00Z",
               "parameters": {"sketch_id": "end", "length": depth, "reverse": True}}
    shell = {"length": 100, "width": 100, "height": 100, "wall_thickness": 2, "floor_thickness": 2}
    cutter = cad._make_feature(feature, feature["parameters"], shell,
                              {"end": (report, wires, report["origin"], raw, authors)}, [], [], [])
    imported = cad._valid(cq.importers.importStep(str(source_step)).val(), "tiny-read")
    native_cut = topology.boolean(imported, cutter, "cut", "end-cut")
    precise_cut = cad._valid(native_cut, "tiny-final")
    row = {"author": {"a_mm": a, "b_mm": b, "height_mm": height, "depth_mm": depth},
           "author_removed_mm3": removed, "raw_removed_mm3": imported.Volume() - native_cut.Volume(),
           "precise_removed_mm3": imported.Volume() - precise_cut.Volume(),
           "remaining_mm3": precise_cut.Volume(), "configured_EPS_mm3": cad.EPS,
           "before_late_valid_would_refuse": imported.Volume() - native_cut.Volume() <= cad.EPS}
    write_record(evidence, "tiny-cut.json", row)
    cq.exporters.export(native_cut, str(evidence / "raw-cut.step"))
    cq.exporters.export(precise_cut, str(evidence / "precise-cut.step"))
    # This extra gate is tighter than the 1e-8 material budget and below the 1e-10 EPS margin.
    assert abs(row["precise_removed_mm3"] - removed) <= 1e-11
    assert row["precise_removed_mm3"] > cad.EPS
    assert row["remaining_mm3"] > cad.EPS and removed > cad.EPS
    project = Project(name="Synthetic imported cut proof", template_id="blank").model_dump(mode="json")
    project.update(features=[feature], sketches=[raw],
        step_imports=[{"import_id": "source", "original_name": "source.step", "file_name": "source.step",
            "size": len(original), "sha256": hashlib.sha256(original).hexdigest(), "assumed_unit": "MM",
            "source_units": inspection["source_units"]}],
        part_definitions=[{"definition_id": "rod", "name": "rod", "kind": "purchased", "import_id": "source",
            "source_node_id": node["source_node_id"], "source_has_geometry": True}],
        instances=[{"instance_id": "rod", "definition_id": "rod", "name": "rod", "pose": node["pose"]}])
    result = cad.build_geometry(project, evidence)
    write_record(evidence, "tiny-build.json", result)
    assert source_step.read_bytes() == original
    # The real cut gate is passed; this tiny fixture still has an independent preview limitation.
    assert result["status"] == "geometry_failure"
    assert result["diagnostics"] == ["rod: tessellation_failure: exact face produced no preview triangles"]
    assert not result["exact"]["valid"]


def test_imported_cap_signature_change_requires_reselection_and_preserves_source_bytes(evidence):
    step = evidence / "source.step"
    cq.exporters.export(independent_prism(), str(step))
    before = step.read_bytes()
    metadata = {"import_id": "source", "file_name": "source.step", "original_name": "source.step",
                "size": len(before), "sha256": hashlib.sha256(before).hexdigest(), "assumed_unit": "MM"}
    pipeline = cad._project_step_sources({"step_imports": [metadata]}, evidence)
    current = next(iter(pipeline["source_shapes"].values()))
    node = next(node for node in pipeline["nodes"] if node["source_has_geometry"])
    # Capture the previous uncorrected face signature from a separate raw transfer.
    legacy = cad._import_topology(cq.importers.importStep(str(step)).val(), metadata, node["source_node_id"])
    legacy_caps = [face for face in legacy.Faces() if face.geomType() == "PLANE"]
    old_keys = [next(iter(topology.entries(legacy)[face][0])) for face in legacy_caps]
    current_caps = [face for face in current.Faces() if face.geomType() == "PLANE"]
    new_keys = [next(iter(topology.entries(current)[face][0])) for face in current_caps]
    assert set(old_keys).isdisjoint(new_keys)
    for key in old_keys:
        assert topology.resolve(current, "face", key) == ("missing", None)
    for key in new_keys:
        status, face = topology.resolve(current, "face", key)
        assert status == "unique" and face in current_caps
    assert_material(current, math.pi * A * B, independent_prism(), evidence)
    assert step.read_bytes() == before
    assert metadata["size"] == len(before) and metadata["sha256"] == hashlib.sha256(before).hexdigest()
    write_record(evidence, "source-key-change.json", {"old_keys": old_keys, "current_keys": new_keys,
        "old_selection_status": "missing", "new_selection_status": "unique", "metadata": metadata,
        "node_id": node["source_node_id"], "source_bytes_unchanged": True})


@pytest.mark.parametrize("fault,error", [("checksum", "step_artifact_hash"), ("size", "step_artifact_missing"),
                                         ("tree-kind", "step_source_mismatch")])
def test_import_metadata_and_physical_node_mismatch_refuse_without_changing_source(fault, error, evidence):
    step = evidence / "source.step"
    cq.exporters.export(independent_prism(), str(step))
    before = step.read_bytes()
    metadata = {"import_id": "source", "file_name": "source.step", "original_name": "source.step",
                "size": len(before), "sha256": hashlib.sha256(before).hexdigest(), "assumed_unit": "MM"}
    project = {"step_imports": [metadata]}
    if fault == "checksum":
        metadata["sha256"] = "0" * 64
    elif fault == "size":
        metadata["size"] += 1
    else:
        inspection = cad.inspect_step(step, "source")
        node = next(node for node in inspection["nodes"] if node["source_has_geometry"])
        project["part_definitions"] = [{"definition_id": "wrong", "name": "wrong", "kind": "reference",
            "import_id": "source", "source_node_id": node["source_node_id"], "source_has_geometry": True}]
    with pytest.raises(cad.GeometryFailure, match=error) as rejected:
        cad._project_step_sources(project, evidence)
    assert step.read_bytes() == before
    write_record(evidence, "refusal.json", {"fault": fault, "error": str(rejected.value),
                                          "source_bytes_unchanged": True, "partial_output": False})
