"""Material checks use author radii, independently of OCCT's inferred pcurve."""
import math

import cadquery as cq
import pytest
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
from OCP.BRepLib import BRepLib
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.Geom import Geom_Plane
from OCP.Geom2d import Geom2d_Ellipse
from OCP.gp import gp_Ax2d, gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d

from app import topology
from app.cad import _read_step_assembly, _step_nodes


def test_native_tshape_membership_matches_partner_across_location_and_orientation():
    shape = cq.Workplane("XY").box(1, 2, 3).val()
    originals = topology._native_copy_members(shape)
    tshapes = {item.wrapped.TShape() for item in originals}
    copied = cq.Shape.cast(BRepBuilderAPI_Copy(shape.wrapped, False, False).Shape())
    for item in originals:
        moved = item.moved(cq.Location((3, -4, 5)))
        reversed_item = cq.Shape.cast(item.wrapped.Reversed())
        for partner in (item, moved, reversed_item):
            assert partner.wrapped.IsPartner(item.wrapped)
            assert partner.wrapped.TShape() in tshapes
    for item in topology._native_copy_members(copied):
        assert item.wrapped.TShape() not in tshapes
        assert not any(item.wrapped.IsPartner(original.wrapped) for original in originals)


def precise_reference(a, b, plane, direction):
    surface = Geom_Plane(gp_Ax3(gp_Pnt(*plane.origin.toTuple()),
                              gp_Dir(*plane.zDir.toTuple()), gp_Dir(*plane.xDir.toTuple())))
    pcurve = Geom2d_Ellipse(gp_Ax2d(gp_Pnt2d(0, 0), gp_Dir2d(1, 0)), a, b)
    edge = cq.Edge(BRepBuilderAPI_MakeEdge(pcurve, surface).Edge())
    wire = cq.Wire.assembleEdges([edge])
    assert BRepLib.BuildCurves3d_s(wire.wrapped)
    face = BRepBuilderAPI_MakeFace(surface, wire.wrapped, True).Face()
    return cq.Shape.cast(BRepPrimAPI_MakePrism(face, direction.wrapped, True).Shape())


def assert_precise_caps(shape):
    for face in shape.Faces():
        if face.geomType() != "PLANE":
            continue
        surface = BRepAdaptor_Surface(face.wrapped)
        for edge in face.Edges():
            if edge.geomType() != "ELLIPSE":
                continue
            c3 = BRepAdaptor_Curve(edge.wrapped)
            c2 = BRepAdaptor_Curve2d(edge.wrapped, face.wrapped)
            assert str(c2.GetType()).endswith("Ellipse")
            assert (c2.FirstParameter(), c2.LastParameter()) == pytest.approx(
                (c3.FirstParameter(), c3.LastParameter()), abs=1e-12)
            for i in range(17):
                t = c3.FirstParameter() + (c3.LastParameter() - c3.FirstParameter()) * i / 16
                uv = c2.Value(t)
                assert c3.Value(t).Distance(surface.Value(uv.X(), uv.Y())) <= 1e-9


@pytest.mark.parametrize("a", [10, 8.00000004], ids=["normal", "near-circle"])
@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reverse"])
def test_shared_profile_prism_preserves_analytic_ellipse_material(a, reverse):
    plane = cq.Plane(origin=(3, -4, 7), xDir=(1, 2, -1), normal=(1, 1, 3))
    edge = cq.Edge.makeEllipse(a, 8)
    face, actual = topology._profile_face({"ellipse": edge}, plane.location, copy_inputs=True)
    assert face.Area() == pytest.approx(math.pi * a * 8, abs=1e-8)
    assert actual["ellipse"] in face.Edges()
    assert_precise_caps(face)
    direction = plane.zDir * (-1 if reverse else 1)
    shape = topology.prism({"ellipse": edge}, plane.location, direction, "root", "profile")
    reference = precise_reference(a, 8, plane, direction)
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(math.pi * a * 8, abs=1e-8)
    assert shape.cut(reference).Volume() <= 1e-8
    assert reference.cut(shape).Volume() <= 1e-8
    assert_precise_caps(shape)
    key = topology.source_key("prism", "root", "profile", "entity", "ellipse", "start")
    assert sum(key in keys for keys, _ in topology.entries(shape).values()) == 1


@pytest.mark.parametrize("a", [10, 8.00000004], ids=["normal", "near-circle"])
@pytest.mark.parametrize("nested", [False, True], ids=["single", "nested"])
def test_actual_step_transfer_preserves_precise_ellipse_material_and_tree(tmp_path, a, nested):
    plane = cq.Plane(origin=(0, 0, 0), xDir=(1, 0, 0), normal=(0, 0, 1))
    reference = precise_reference(a, 8, plane, plane.zDir)
    path = tmp_path / "ellipse.step"
    if nested:
        child = cq.Assembly(name="component")
        child.add(reference, name="ellipse", loc=cq.Location((3, 4, 5)))
        assembly = cq.Assembly(name="root")
        assembly.add(child, name="component", loc=cq.Location((10, 20, 30)))
        assembly.save(str(path))
    else:
        cq.exporters.export(reference, str(path))
    original = path.read_bytes()
    assembly, units = _read_step_assembly(path, "MM")
    nodes, shapes = _step_nodes(assembly, "source")
    assert units and len(shapes) == 1
    shape = next(iter(shapes.values()))
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(math.pi * a * 8, abs=1e-8)
    assert_precise_caps(shape)
    assert path.read_bytes() == original
    if nested:
        by_name = {item["name"]: item for item in nodes}
        assert by_name["ellipse"]["parent_source_node_id"] == by_name["component"]["source_node_id"]
        assert by_name["ellipse"]["pose"]["translation_mm"] == pytest.approx([3, 4, 5], abs=1e-9)
        assert by_name["component"]["pose"]["translation_mm"] == pytest.approx([10, 20, 30], abs=1e-9)


def test_near_circle_author_sketch_commit_drawing_and_invalid_edit_preserve_version(tmp_path):
    from hashlib import sha256
    from fastapi.testclient import TestClient
    from app.cad import build_geometry
    from app.drawing import create_drawing_pdf
    from app.main import create_app
    from auth_helpers import login

    with TestClient(create_app(tmp_path / "data", build=build_geometry)) as client:
        login(client)
        project = client.post("/api/v1/projects", json={"template_id": "blank"}).json()
        url = f"/api/v1/projects/{project['id']}"
        entity = {"entity_id": "ellipse", "type": "ellipse", "center": [0, 0],
                  "major_radius": 8.00000004, "minor_radius": 8,
                  "rotation_degrees": 30, "construction": False}
        sketch = {"sketch_id": "profile", "name": "椭圆", "plane": "XZ", "entities": [entity],
                  "constraints": [{"constraint_id": "fixed", "kind": "fixed", "entity_ids": ["ellipse"]}]}
        saved = client.post(url + "/tools", json={"tool": "create_sketch", "expected_version": 1,
                                                 "arguments": {"sketch": sketch}})
        assert saved.status_code == 200, saved.text
        created = client.post(url + "/tools", json={"tool": "create_feature", "expected_version": 2,
            "arguments": {"feature": {"feature_id": "root", "name": "拉伸", "type": "extrude",
                "parameters": {"sketch_id": "profile", "length": 1, "reverse": True}, "depends_on": []}}})
        assert created.status_code == 200, created.text
        project = created.json()["project"]
        assert project["geometry"]["exact"]["volume_mm3"] == pytest.approx(math.pi * 8.00000004 * 8, abs=1e-8)
        path = client.app.state.service.store.artifact_dir(project["id"], 3) / "model.step"
        original = path.read_bytes()
        pdf = create_drawing_pdf(project, path, sha256(original).hexdigest(), None, None, None)
        assert pdf.startswith(b"%PDF")
        (tmp_path / "drawing.pdf").write_bytes(pdf)
        invalid = {**sketch, "entities": [{**entity, "major_radius": 8.0000000005}]}
        rejected = client.post(url + "/tools", json={"tool": "update_sketch", "expected_version": 3,
            "arguments": {"sketch": invalid}})
        assert rejected.status_code == 422
        assert "ellipse" in rejected.text.casefold()
        assert client.get(url).json() == project
        assert path.read_bytes() == original
