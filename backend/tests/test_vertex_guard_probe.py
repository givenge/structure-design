import cadquery as cq
import pytest
from OCP.Standard import Standard_Failure

from app import topology


@pytest.mark.parametrize("recipe", ["same"])
def test_probe_repeated_circle_authors_cannot_turn_a_parameter_seam_into_a_unique_vertex(tmp_path, recipe):
    circle = cq.Edge.makeCircle(3)
    edges = {"circle-a": circle, "circle-b": circle}
    face, actual = topology._profile_face(edges, cq.Location())
    assert face.isValid() and len(face.Edges()) == 1
    assert len(actual) == 2 and len(set(actual.values())) == 1
    shape = topology.prism(edges, cq.Location(), cq.Vector(0, 0, 5), "round", "profile")
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(face.Area() * 5)
    step = tmp_path / f"{recipe}.step"
    cq.exporters.export(shape, str(step))
    restored = cq.importers.importStep(str(step)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
    assert shape.Vertices()
    assert all(not topology.describe(shape, vertex)["source_keys"] for vertex in shape.Vertices())


def test_probe_repeated_circle_authors_revolve_seams_are_not_unique_vertices(tmp_path):
    circle = cq.Edge.makeCircle(3)
    edges = {"circle-a": circle, "circle-b": circle}
    location = cq.Location(cq.Plane(cq.Vector(5, 0, 0), cq.Vector(1, 0, 0), cq.Vector(0, -1, 0)))
    shape = topology.revolve(edges, location, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1),
                             120, "round", "profile")
    assert shape.isValid() and len(shape.Solids()) == 1
    step = tmp_path / "same-revolve.step"
    cq.exporters.export(shape, str(step))
    restored = cq.importers.importStep(str(step)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
    assert shape.Vertices()
    assert all(not topology.describe(shape, vertex)["source_keys"] for vertex in shape.Vertices())


@pytest.mark.parametrize("kind", ["sweep", "loft"])
def test_probe_one_actual_circle_with_two_author_ids_keeps_sweep_or_loft_step(tmp_path, kind):
    circle = cq.Edge.makeCircle(3)
    authors = {"circle-a": circle, "circle-b": circle}
    if kind == "sweep":
        shape = topology.sweep(authors, cq.Location(), {"path": cq.Edge.makeLine((0, 0, 0), (0, 0, 5))},
                               cq.Location(), "round", "profile", "trajectory")
    else:
        top = cq.Edge.makeCircle(3)
        with pytest.raises(Standard_Failure, match="command not done"):
            topology.loft([authors, {"circle-a": top, "circle-b": top}],
                          [cq.Location(), cq.Location((0, 0, 5))], "round", ["bottom", "top"], False)
        return
    assert shape.isValid() and len(shape.Solids()) == 1
    step = tmp_path / f"{kind}.step"
    cq.exporters.export(shape, str(step))
    restored = cq.importers.importStep(str(step)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
