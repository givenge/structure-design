import cadquery as cq

from app import topology
from app.cad import _rounded_profile


def test_profile_face_preserves_authored_edge_identity():
    for radius in (0, 3):
        edges = _rounded_profile(40, 30, radius)
        face, actual = topology._profile_face(edges, cq.Location())
        assert set(actual.values()) == set(face.outerWire().Edges())


def test_duplicate_face_role_and_its_boundaries_remain_ambiguous():
    shape = topology.box(20, 30, 5, "blank")
    key = topology.source_key("template", "blank", "face", "Top")
    _, top = topology.resolve(shape, "face", key)
    _, bottom = topology.resolve(shape, "face", topology.source_key("template", "blank", "face", "Bottom"))
    roles = [(face, "repeated" if face in (top, bottom) else str(index))
             for index, face in enumerate(shape.Faces())]
    topology._template_sources(shape, roles, "repeated")
    repeated = topology.source_key("template", "repeated", "face", "repeated")
    assert topology.resolve(shape, "face", repeated)[0] == "ambiguous"
    for edge in top.Edges() + bottom.Edges():
        assert topology.describe(shape, edge)["source_status"] == "ambiguous"


def test_cylinder_seam_cannot_become_a_template_boundary():
    shape = cq.Solid.makeCylinder(3, 5)
    sides = [face for face in shape.Faces() if face.geomType() == "CYLINDER"]
    caps = [face for face in shape.Faces() if face.geomType() == "PLANE"]
    topology._template_sources(shape, [(sides[0], "side"), (caps[0], "first"), (caps[1], "second")], "cylinder")
    seams = [edge for edge in shape.Edges() if edge.geomType() == "LINE"]
    assert len(seams) == 1
    assert topology.describe(shape, seams[0])["source_status"] == "untracked"
    assert all(topology.describe(shape, edge)["source_status"] == "unique"
               for edge in shape.Edges() if edge not in seams)
