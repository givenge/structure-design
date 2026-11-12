import io
import json
import math
from pathlib import Path

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRep import BRep_Builder

from app import topology
from app import cad
from app.sketch_solver import solve_sketch


FIXTURE = Path(__file__).resolve().parents[2] / "fixtures/multisegment-shared-arc-notch.json"


def brep(shape):
    stream = io.BytesIO()
    assert shape.exportBrep(stream)
    return stream.getvalue()


def profile():
    report, wires, authors = solve_sketch(json.loads(FIXTURE.read_text()), return_entity_edges=True)
    assert report["status"] == "fully_constrained" and len(wires) == 1 and wires[0].IsClosed()
    return wires[0], authors


def material(height):
    block = cq.Solid.makeBox(8, 3.5, height, cq.Vector(-4, 1.5, 0))
    notch = cq.Solid.makeBox(3, 5, height, cq.Vector(-1.5, 0, 0))
    return block.cut(notch.cut(cq.Solid.makeCylinder(3, height)))


def assert_material(shape, reference, path):
    assert shape.isValid() and reference.isValid() and len(shape.Solids()) == 1
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    for result in (shape, restored):
        assert abs(topology.volume(result) - topology.volume(reference)) < 1e-8
        assert abs(topology.volume(result.cut(reference))) < 1e-8
        assert abs(topology.volume(reference.cut(result))) < 1e-8


def test_real_multisegment_profile_keeps_final_edges_and_authored_endpoints():
    wire, authors = profile()
    original = brep(wire), {key: brep(edge) for key, edge in authors.items()}
    face, actual = topology._profile_face(authors, cq.Location(), copy_inputs=True)
    assert face.isValid() and not face.innerWires()
    assert abs(topology.area(face) - (13 + 1.5 * math.sqrt(6.75) + 9 * math.asin(.5))) < 1e-8
    split = actual["outer-2"].Edges()
    assert len(split) == 2 and set(split) <= set(face.outerWire().Edges())
    assert sorted(BRep_Tool.Range_s(edge.wrapped) for edge in split) == [(0., 2.5), (5.5, 8.)]
    assert all(BRep_Tool.SameParameter_s(edge.wrapped) and BRep_Tool.SameRange_s(edge.wrapped)
               for edge in face.Edges())
    assert "notch-top" not in actual and "inner-b-left" not in actual and "inner-b-right" not in actual
    assert actual["inner-a"].ShapeType() == "Compound" and len(actual["inner-a"].Edges()) == 1
    vertices = list(topology._author_vertex_roles(face, actual, authors, cq.Location()))
    assert vertices
    assert all(abs(abs(vertex.Center().x) - 1.5) > 1e-9
               or all(abs(vertex.Center().y - y) > 1e-9 for y in (5, math.sqrt(6.75)))
               for vertex, _, _ in vertices)
    assert original == (brep(wire), {key: brep(edge) for key, edge in authors.items()})


def test_multisegment_prism_preserves_material_shared_keys_and_recreation(tmp_path):
    keys = set()
    for height in (3, 4):
        wire, authors = profile()
        original = brep(wire), {key: brep(edge) for key, edge in authors.items()}
        shape = topology.prism(authors, cq.Location(), cq.Vector(0, 0, height), "body", "profile")
        assert_material(shape, material(height), tmp_path / f"prism-{height}.step")
        for kind, role in (("edge", "start"), ("edge", "end"), ("face", "side")):
            key = topology.source_key("prism", "body", "profile", "entity", "outer-2", role)
            keys.add((kind, key))
            assert topology.resolve(shape, kind, key) == ("ambiguous", None)
            members = shape.Edges() if kind == "edge" else shape.Faces()
            descendants = [item for item in members if key in topology.describe(shape, item)["source_keys"]]
            assert len(descendants) == 2
        for cap in ("start", "end"):
            status, _ = topology.resolve(shape, "face", topology.source_key("prism", "body", "profile", "cap", cap))
            assert status == "unique"
        assert original == (brep(wire), {key: brep(edge) for key, edge in authors.items()})
    _, authors = profile()
    recreated = topology.prism(authors, cq.Location(), cq.Vector(0, 0, 4), "body", "profile", ["new-body", "profile"])
    for kind, key in keys:
        assert topology.resolve(recreated, kind, key)[0] == "missing"


@pytest.mark.parametrize("kind", ["template", "sweep", "revolve", "loft"])
def test_multisegment_profile_builders_keep_actual_shared_sources(kind, tmp_path):
    wire, authors = profile()
    original = brep(wire), {key: brep(edge) for key, edge in authors.items()}
    reference = material(3)
    if kind == "template":
        shape = topology.template_solid(authors, None, 3, "body")
        key = topology.source_key("template", "body", "face", "outer-2")
        target_kind = "face"
    elif kind == "sweep":
        shape = topology.sweep(authors, cq.Location(), {"trajectory": cq.Edge.makeLine((0, 0, 0), (0, 0, 3))},
                               cq.Location(), "body", "profile", "path")
        key = topology.source_key("sweep", "body", "profile", "path", "entity", "outer-2", "path", "trajectory", "side")
        target_kind = "face"
    elif kind == "revolve":
        location = cq.Plane(origin=(10, 0, 0), xDir=(1, 0, 0), normal=(0, -1, 0)).location
        base = next(face for face in material(1).Faces() if abs(face.Center().z) < 1e-9).moved(location)
        reference = cq.Solid.revolve(base.outerWire(), [], 120, cq.Vector(), cq.Vector(0, 0, 1))
        shape = topology.revolve(authors, location, cq.Vector(), cq.Vector(0, 0, 1), 120, "body", "profile")
        key = topology.source_key("revolve", "body", "profile", "entity", "outer-2", "side")
        target_kind = "face"
    else:
        _, top = profile()
        shape = topology.loft([authors, top], [cq.Location(), cq.Location((0, 0, 3))], "body", ["bottom", "top"], True,
                              shared_profiles=[True, True])
        key = topology.source_key("loft", "body", "bottom", "section", "bottom", "entity", "outer-2", "boundary")
        target_kind = "edge"
    assert_material(shape, reference, tmp_path / f"{kind}.step")
    assert topology.resolve(shape, target_kind, key) == ("ambiguous", None)
    members = shape.Edges() if target_kind == "edge" else shape.Faces()
    assert sum(key in topology.describe(shape, item)["source_keys"] for item in members) == 2
    assert original == (brep(wire), {key: brep(edge) for key, edge in authors.items()})


def test_split_parameter_healing_rejects_changed_trim_without_mutating_authors(monkeypatch):
    wire, authors = profile()
    original = brep(wire), {key: brep(edge) for key, edge in authors.items()}
    native_fixer = topology.ShapeFix_Edge

    class ChangedTrim:
        def FixSameParameter(self, edge, face, tolerance):
            native_fixer().FixSameParameter(edge, face, tolerance)
            first, last = BRep_Tool.Range_s(edge)
            BRep_Builder().Range(edge, first + 1e-5, last)

    monkeypatch.setattr(topology, "ShapeFix_Edge", ChangedTrim)
    with pytest.raises(ValueError, match="split profile edge.*(support|parameters)"):
        topology._profile_face(authors, cq.Location())
    assert original == (brep(wire), {key: brep(edge) for key, edge in authors.items()})


@pytest.mark.parametrize("reference_kind", ["invalid", "changed"])
def test_public_split_repair_rejects_invalid_or_changed_material_reference(monkeypatch, reference_kind):
    sketch = json.loads(FIXTURE.read_text())
    report, wires, authors = solve_sketch(sketch, return_entity_edges=True)
    original = brep(wires[0]), {key: brep(edge) for key, edge in authors.items()}
    raw = cq.Face.makeFromWires(wires[0].copy())
    assert not raw.isValid()
    reference = raw if reference_kind == "invalid" else cq.Face.makePlane(8, 5)
    monkeypatch.setattr(cad, "_step_material_reference", lambda shape: reference)
    with pytest.raises(cad.GeometryFailure, match="profile.*(reference|material)"):
        cad._make_feature({"type": "extrude", "feature_id": "body"},
                          {"sketch_id": "profile", "length": 3, "reverse": False},
                          {"length": 8, "width": 5, "height": 3, "wall_thickness": 1, "floor_thickness": 1},
                          {"profile": (report, wires, [0, 0, 0], sketch, authors)}, [], [], [])
    assert original == (brep(wires[0]), {key: brep(edge) for key, edge in authors.items()})
