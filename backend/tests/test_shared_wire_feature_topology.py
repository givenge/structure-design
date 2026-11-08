"""Real shared sweep acceptance and legacy material-boundary evidence."""
from sketch_fixtures import authored_arc

import math

import cadquery as cq
import pytest

from app import topology
from app.cad import _authored_edges, _make_feature, _plane_for_sketch, build_geometry
from test_topology_history import block_project
from test_coincident_sketch_topology import (
    CONSUMED, SHELL, SURVIVING, all_keys, assert_same_solid, shared_arc_sketch, solved,
)


def sweep_path(kind="line", length=8):
    if kind == "arc":
        radius = 20
        entities = [authored_arc({"entity_id": "trajectory", "type": "arc", "start": [0, 0],
                     "through": [radius * (1 - math.sqrt(.5)), radius * math.sqrt(.5)], "end": [radius, radius]})]
    else:
        entities = [{"entity_id": "trajectory", "type": "line", "start": [0, 0], "end": [0, length]}]
        if kind == "elbow":
            entities.append({"entity_id": "continuation", "type": "line", "start": [0, length], "end": [6, length + 6]})
    return {"sketch_id": "path", "name": "Path", "plane": "XZ", "entities": entities,
            "constraints": [{"kind": "fixed", "entity_ids": [entity["entity_id"]]} for entity in entities]}


def shared_sweep(profile, path):
    return _make_feature({"type": "sweep", "feature_id": "shared-sweep"},
                         {"profile_sketch_id": "profile", "path_sketch_id": "path"}, SHELL,
                         {"profile": profile, "path": path}, [], [], [])


def sweep_key(*role):
    return topology.source_key("sweep", "shared-sweep", "profile", "path", *role)


def assert_sweep_authors(shape, path_entities):
    for entity_id in SURVIVING:
        for path_entity in path_entities:
            status, face = topology.resolve(shape, "face", sweep_key("entity", entity_id, "path", path_entity, "side"))
            assert status == "unique" and face.Area() > 0
        for role in ("start", "end"):
            status, edge = topology.resolve(shape, "edge", sweep_key("entity", entity_id, role))
            assert status == "unique" and edge.Length() > 0
    for role in ("start", "end"):
        status, face = topology.resolve(shape, "face", sweep_key("cap", role))
        assert status == "unique" and face.Area() > 0
    for entity_id in CONSUMED:
        for path_entity in path_entities:
            assert topology.resolve(shape, "face", sweep_key("entity", entity_id, "path", path_entity, "side"))[0] == "missing"
        for role in ("start", "end"):
            assert topology.resolve(shape, "edge", sweep_key("entity", entity_id, role))[0] == "missing"


@pytest.mark.parametrize("path_kind", ["line", "arc", "elbow"])
def test_shared_sweep_fixed_profile_matches_legacy_step_and_actual_authors(tmp_path, path_kind):
    profile = solved(shared_arc_sketch())
    path = solved(sweep_path(path_kind))
    profile_wire = profile[1][0].moved(_plane_for_sketch(profile[0], profile[2]).location)
    path_wire = path[1][0].moved(_plane_for_sketch(path[0], path[2]).location)
    expected = cq.Solid.sweep(profile_wire, [], path_wire, True, False)
    candidate = shared_sweep(profile, path)
    assert_matches_legacy_step(candidate, expected, tmp_path, path_kind)
    assert_sweep_authors(candidate, list(path[4]))


def test_shared_sweep_sources_follow_radius_and_path_length_without_inner_arc_identity(tmp_path):
    original = shared_sweep(solved(shared_arc_sketch()), solved(sweep_path()))
    profile = solved(shared_arc_sketch(radius=6))
    path = solved(sweep_path(length=12))
    resized = shared_sweep(profile, path)
    expected = cq.Solid.sweep(profile[1][0], [], path[1][0].moved(cq.Plane.named("XZ").location), True, False)
    assert_matches_legacy_step(resized, expected, tmp_path, "resized")
    assert_sweep_authors(resized, ["trajectory"])
    assert all_keys(resized) == all_keys(original)
    _, cap = topology.resolve(resized, "face", sweep_key("cap", "end"))
    assert cap.Center().z == pytest.approx(12)
    _, outer = topology.resolve(resized, "face", sweep_key("entity", "outer-b", "path", "trajectory", "side"))
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    assert BRepAdaptor_Surface(outer.wrapped).Cylinder().Radius() == pytest.approx(6)


def test_shared_sweep_real_cad_tracks_only_final_boundary_authors(tmp_path):
    profile = solved(shared_arc_sketch())
    path = solved(sweep_path())
    shape = _make_feature({"type": "sweep", "feature_id": "shared-sweep"},
                          {"profile_sketch_id": "profile", "path_sketch_id": "path"}, SHELL,
                          {"profile": profile, "path": path}, [], [], [])
    expected = cq.Solid.sweep(profile[1][0], [], path[1][0].moved(cq.Plane.named("XZ").location), True, False)
    assert_matches_legacy_step(shape, expected, tmp_path, "cad")
    assert_sweep_authors(shape, ["trajectory"])
    assert len(topology.entries(shape)) == 18




def assert_matches_legacy_step(candidate, expected, directory, name):
    baseline_path = directory / f"{name}-legacy.step"
    cq.exporters.export(expected, str(baseline_path))
    baseline = cq.importers.importStep(str(baseline_path)).val()
    assert baseline.isValid() and len(baseline.Solids()) == 1
    assert baseline.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    assert_same_solid(candidate, baseline, directory / f"{name}-candidate.step")


def test_shared_sweep_raw_duplicate_walls_have_boolean_and_point_classification_limits(tmp_path):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_OUT
    from OCP.gp import gp_Pnt

    profile = solved(shared_arc_sketch())
    path = solved(sweep_path())
    legacy = cq.Solid.sweep(profile[1][0], [], path[1][0].moved(cq.Plane.named("XZ").location), True, False)
    fixed = shared_sweep(profile, path)
    assert len(legacy.Faces()) == 8 and len(fixed.Faces()) == 6
    for shape in (legacy, fixed):
        assert shape.isValid() and len(shape.Solids()) == 1
        assert shape.cut(shape).Volume() < 1e-7
        assert shape.intersect(shape).Volume() == pytest.approx(shape.Volume(), rel=1e-7)
        classifier = BRepClass3d_SolidClassifier(shape.wrapped)
        classifier.PerformInfinitePoint(1e-6)
        assert classifier.State() == TopAbs_OUT
        classifier.Perform(gp_Pnt(0, 2, 4), 1e-6)
        assert classifier.State() == TopAbs_IN
        classifier.Perform(gp_Pnt(0, 6, 4), 1e-6)
        assert classifier.State() == TopAbs_OUT
        classifier.Perform(gp_Pnt(0, 3, 4), 1e-6)
        assert classifier.State() == (TopAbs_ON if shape is legacy else TopAbs_IN)
    assert legacy.Volume() == pytest.approx(fixed.Volume(), rel=1e-7)
    assert fixed.cut(legacy).Volume() == pytest.approx(fixed.Volume(), rel=1e-7)
    assert legacy.cut(fixed).Volume() == pytest.approx(legacy.Volume(), rel=1e-7)
    assert_matches_legacy_step(fixed, legacy, tmp_path, "material")
    slab = cq.Solid.makeBox(30, 20, .2, cq.Vector(-15, -4, 3.9))
    expected_area = cq.Face.makeFromWires(profile[1][0]).Area()
    assert legacy.intersect(slab).Volume() / .2 == pytest.approx(expected_area, rel=1e-7)
    assert fixed.intersect(slab).Volume() / .2 == pytest.approx(expected_area, rel=1e-7)


@pytest.mark.parametrize("path_kind", ["line", "arc", "elbow"])
def test_fixed_shared_sweep_classifies_actual_material_and_exterior_points(path_kind):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
    from OCP.gp import gp_Pnt

    profile = solved(shared_arc_sketch())
    path = solved(sweep_path(path_kind))
    shape = shared_sweep(profile, path)
    center = (20 * (1 - math.sqrt(.5)), 20 * math.sqrt(.5)) if path_kind == "arc" else (0, 4)
    classifier = BRepClass3d_SolidClassifier(shape.wrapped)
    for y in (2, 3, 4):
        classifier.Perform(gp_Pnt(center[0], y, center[1]), 1e-6)
        assert classifier.State() == TopAbs_IN
    for y in (1, 6):
        classifier.Perform(gp_Pnt(center[0], y, center[1]), 1e-6)
        assert classifier.State() == TopAbs_OUT
    classifier.PerformInfinitePoint(1e-6)
    assert classifier.State() == TopAbs_OUT


def sweep_project():
    project = block_project()
    project["sketches"] = [shared_arc_sketch(), sweep_path()]
    project["features"][0]["type"] = "sweep"
    project["features"][0]["parameters"] = {"profile_sketch_id": "profile", "path_sketch_id": "path"}
    return project


def project_source_keys(result):
    return {key for ref in result["parts"][0]["topology_refs"] for key in ref["source_keys"]}


def test_shared_sweep_real_build_cache_reuses_context_and_recomputes_changed_material(tmp_path):
    project = sweep_project()
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    keys = project_source_keys(first)
    assert keys
    old_step = (tmp_path / "first" / "model.step").read_bytes()
    project["current_version"] = 2
    repeated = build_geometry(project, tmp_path / "repeated")
    assert repeated["status"] == "success", repeated["diagnostics"]
    assert repeated["recomputed_feature_ids"] == []
    assert project_source_keys(repeated) == keys
    project["current_version"] = 3
    project["sketches"] = [shared_arc_sketch(radius=6), sweep_path(length=12)]
    resized = build_geometry(project, tmp_path / "resized")
    assert resized["status"] == "success", resized["diagnostics"]
    assert "block" in resized["recomputed_feature_ids"]
    assert project_source_keys(resized) == keys
    restored = cq.importers.importStep(str(tmp_path / "resized" / "model.step")).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    actual = shared_sweep(solved(shared_arc_sketch(radius=6)), solved(sweep_path(length=12)))
    assert restored.Volume() == pytest.approx(actual.Volume(), rel=1e-7)
    assert restored.cut(actual).Volume() < 1e-6
    assert actual.cut(restored).Volume() < 1e-6
    assert (tmp_path / "first" / "model.step").read_bytes() == old_step


@pytest.mark.parametrize("author", ["feature", "profile", "path"])
def test_shared_sweep_creation_identity_changes_cannot_reuse_old_source_or_rewrite_step(tmp_path, author):
    project = sweep_project()
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    old_keys = project_source_keys(first)
    assert old_keys
    old_step = (tmp_path / "first" / "model.step").read_bytes()
    target = project["features"][0] if author == "feature" else project["sketches"][0 if author == "profile" else 1]
    target["created_at"] = "2026-11-03T01:00:00Z"
    project["current_version"] = 2
    recreated = build_geometry(project, tmp_path / "recreated")
    assert recreated["status"] == "success", recreated["diagnostics"]
    assert "block" in recreated["recomputed_feature_ids"]
    new_keys = project_source_keys(recreated)
    assert new_keys and new_keys.isdisjoint(old_keys)
    shape = cq.importers.importStep(str(tmp_path / "recreated" / "model.step")).val()
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(first["exact"]["volume_mm3"], rel=1e-7)
    assert (tmp_path / "first" / "model.step").read_bytes() == old_step


def test_shared_sweep_reauthoring_same_outer_geometry_marks_old_source_missing(tmp_path):
    project = sweep_project()
    first = build_geometry(project, tmp_path / "first")
    assert first["status"] == "success", first["diagnostics"]
    old_key = topology.source_key("sweep", "block", "profile", "path", "entity", "outer-b", "path", "trajectory", "side")
    assert old_key in project_source_keys(first)
    old_step = (tmp_path / "first" / "model.step").read_bytes()
    for entity in project["sketches"][0]["entities"]:
        if entity["entity_id"] == "outer-b":
            entity["entity_id"] = "outer-new"
    for constraint in project["sketches"][0]["constraints"]:
        constraint["entity_ids"] = ["outer-new" if entity_id == "outer-b" else entity_id for entity_id in constraint["entity_ids"]]
    project["current_version"] = 2
    rebuilt = build_geometry(project, tmp_path / "rebuilt")
    assert rebuilt["status"] == "success", rebuilt["diagnostics"]
    assert "block" in rebuilt["recomputed_feature_ids"]
    keys = project_source_keys(rebuilt)
    assert old_key not in keys
    new_key = topology.source_key("sweep", "block", "profile", "path", "entity", "outer-new", "path", "trajectory", "side")
    assert new_key in keys
    original = cq.importers.importStep(str(tmp_path / "first" / "model.step")).val()
    changed = cq.importers.importStep(str(tmp_path / "rebuilt" / "model.step")).val()
    assert original.isValid() and changed.isValid()
    assert changed.cut(original).Volume() < 1e-6
    assert original.cut(changed).Volume() < 1e-6
    assert (tmp_path / "first" / "model.step").read_bytes() == old_step


def test_shared_sweep_solver_only_path_weld_retains_legacy_fallback_without_sources(tmp_path):
    profile = solved(shared_arc_sketch())
    path_sketch = sweep_path("elbow")
    path_sketch["entities"][0]["end"][1] -= 0.5e-6
    path = solved(path_sketch)
    assert _authored_edges(path) is None
    shape = shared_sweep(profile, path)
    expected = cq.Solid.sweep(profile[1][0], [], path[1][0].moved(cq.Plane.named("XZ").location), True, False)
    assert_same_solid(shape, expected, tmp_path / "weld.step")
    assert not topology.entries(shape)
