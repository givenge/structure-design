import cadquery as cq
import pytest
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
from OCP.gp import gp_Pnt

from app import topology
from app.cad import _authored_edges, _make_feature, build_geometry
from test_coincident_sketch_topology import SHELL, shared_arc_sketch, solved
from test_shared_wire_feature_topology import sweep_path
from test_topology_history import block_project


def frame_sketch():
    polygons = [
        [(0, 0), (3, 0), (3, 3), (3, 9), (3, 12), (0, 12)],
        [(3, 0), (9, 0), (9, 3), (3, 3)],
        [(9, 0), (12, 0), (12, 12), (9, 12), (9, 9), (9, 3)],
        [(3, 9), (9, 9), (9, 12), (3, 12)],
    ]
    entities = [{"entity_id": f"strip{index}-edge{edge_index}", "type": "line", "start": list(point),
                 "end": list(polygons[index][(edge_index + 1) % len(polygons[index])])}
                for index in (3, 2, 1, 0) for edge_index, point in enumerate(polygons[index])]
    return {"sketch_id": "profile", "name": "Four shared strips", "entities": entities,
            "constraints": [{"kind": "fixed", "entity_ids": [entity["entity_id"]]} for entity in entities]}


def state(shape, point):
    classifier = BRepClass3d_SolidClassifier(shape.wrapped)
    classifier.Perform(gp_Pnt(*point), 1e-6)
    return classifier.State()


def frame_profile():
    profile = solved(frame_sketch())
    assert profile[0]["closed_wire_count"] == len(profile[1]) == 1
    face, _ = topology._profile_face(profile[4], cq.Location())
    assert face.isValid() and face.Area() == pytest.approx(108)
    assert len(face.innerWires()) == 1
    assert _authored_edges(profile, face_profile=True) is not None
    return profile


def test_sweep_primitive_rejects_inner_wires_instead_of_filling_the_material_region():
    profile = frame_profile()
    path = solved(sweep_path())
    with pytest.raises(ValueError, match="inner"):
        topology.sweep(profile[4], cq.Location(), path[4], cq.Plane.named("XZ").location,
                       "frame", "profile", "path")


def test_cad_inner_wire_sweep_keeps_raw_recipe_and_preserves_previous_valid_step_on_failure(tmp_path):
    profile = frame_profile()
    path = solved(sweep_path())
    parameters = {"profile_sketch_id": "profile", "path_sketch_id": "path"}
    original = cq.Solid.sweep(profile[1][0], [], path[1][0].moved(cq.Plane.named("XZ").location), True, False)
    fallback = _make_feature({"type": "sweep", "feature_id": "frame"}, parameters,
                             SHELL, {"profile": profile, "path": path}, [], [], [])
    assert fallback.Volume() == pytest.approx(original.Volume())
    assert fallback.Volume() == pytest.approx(864)
    assert not topology.entries(fallback)
    assert state(fallback, (6, 6, 4)) == TopAbs_OUT

    project = block_project()
    project["sketches"] = [shared_arc_sketch(), sweep_path()]
    project["features"][0]["type"] = "sweep"
    project["features"][0]["parameters"] = parameters
    accepted = build_geometry(project, tmp_path / "accepted")
    assert accepted["status"] == "success", accepted["diagnostics"]
    old_path = tmp_path / "accepted" / "model.step"
    old_step = old_path.read_bytes()
    old_shape = cq.importers.importStep(str(old_path)).val()
    assert old_shape.isValid() and len(old_shape.Solids()) == 1
    old_volume = accepted["exact"]["volume_mm3"]
    assert old_shape.Volume() == pytest.approx(old_volume, rel=1e-7)
    project["current_version"] = 2
    project["sketches"][0] = frame_sketch()
    rejected = build_geometry(project, tmp_path / "rejected")
    assert rejected["status"] == "geometry_failure", rejected["diagnostics"]
    assert not rejected["exact"]["valid"]
    assert any("invalid_solid" in reason for reason in rejected["diagnostics"]), rejected["diagnostics"]
    assert old_path.read_bytes() == old_step
    historical = cq.importers.importStep(str(old_path)).val()
    assert historical.isValid() and historical.Volume() == pytest.approx(old_volume, rel=1e-7)


def test_shared_frame_full_face_prism_keeps_the_real_hole_and_its_source(tmp_path):
    profile = frame_profile()
    prism = _make_feature({"type": "extrude", "feature_id": "frame"},
                          {"sketch_id": "profile", "length": 8, "reverse": False}, SHELL,
                          {"profile": profile}, [], [], [])
    assert prism.isValid() and len(prism.Solids()) == 1
    assert prism.Volume() == pytest.approx(864)
    assert state(prism, (6, 6, 4)) == TopAbs_OUT
    assert state(prism, (1, 6, 4)) == TopAbs_IN
    key = topology.source_key("prism", "frame", "profile", "entity", "strip0-edge2", "side")
    status, inner_wall = topology.resolve(prism, "face", key)
    assert status == "unique" and inner_wall.Area() == pytest.approx(48)
    step = tmp_path / "frame-prism.step"
    cq.exporters.export(prism, str(step))
    restored = cq.importers.importStep(str(step)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(864, rel=1e-7)
    assert state(restored, (6, 6, 4)) == TopAbs_OUT
    assert state(restored, (1, 6, 4)) == TopAbs_IN
    assert prism.cut(restored).Volume() < 1e-6
    assert restored.cut(prism).Volume() < 1e-6
