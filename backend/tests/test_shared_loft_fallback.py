import cadquery as cq
import pytest

from app import topology
from app.cad import _authored_edges, _make_feature, _plane_for_sketch
from test_coincident_sketch_topology import SHELL, shared_arc_sketch, solved
from test_shared_loft_probe import restored_step


def test_mixed_retained_discarded_loft_rejects_membrane_and_keeps_valid_legacy_step(tmp_path):
    data = []
    for index, radius in enumerate((5, 6, 7)):
        sketch = shared_arc_sketch(radius)
        sketch["sketch_id"] = f"section{index}"
        sketch["origin"] = [0, 0, 4 * index]
        if index == 1:
            next(entity for entity in sketch["entities"] if entity["entity_id"] == "inner-b")["through"] = [0, 3.25]
        data.append(solved(sketch, origin=sketch["origin"]))
    defaults = [_authored_edges(item) for item in data]
    assert defaults[0] is None and len(defaults[1]) == 6 and defaults[2] is None
    shared = [authors is None for authors in defaults]
    authors = [default if default is not None else _authored_edges(item, face_profile=True)
               for default, item in zip(defaults, data)]
    assert shared == [True, False, True]
    assert all(item is not None and len(item) == 6 for item in authors)
    faces = [topology._profile_face(item[4], cq.Location(), copy_inputs=True) for item in data]
    assert all(face.isValid() for face, _ in faces)
    assert [len(actual) for _, actual in faces] == [4, 6, 4]
    solver_wires = [item[1][0] for item in data]
    assert all(wire.isValid() and wire.IsClosed() and len(wire.Edges()) == 6 for wire in solver_wires)
    locations = [_plane_for_sketch(item[0], item[2]).location for item in data]
    ids = [item[3]["sketch_id"] for item in data]
    legacy = cq.Solid.makeLoft([wire.copy().moved(location) for wire, location in zip(solver_wires, locations)], False)
    assert legacy.isValid() and len(legacy.Solids()) == 1
    baseline = restored_step(legacy, tmp_path / "mixed-legacy.step")
    with pytest.raises(ValueError, match="both retained and discarded authors"):
        topology.loft(authors, locations, "mixed-loft", ids, False,
                      shared_profiles=shared, solver_wires=solver_wires)
    fallback = _make_feature({"type": "loft", "feature_id": "mixed-loft"},
                             {"section_sketch_ids": ids, "ruled": False}, SHELL,
                             dict(zip(ids, data)), [], [], [])
    assert fallback.isValid() and len(fallback.Solids()) == 1
    assert not topology.entries(fallback)
    candidate = restored_step(fallback, tmp_path / "mixed-fallback.step")
    assert abs(candidate.cut(baseline).Volume()) < 1e-6
    assert abs(baseline.cut(candidate).Volume()) < 1e-6
