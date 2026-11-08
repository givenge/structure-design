"""Restricted open LINE-path weld probes use actual history before public source assertions."""

import json

import cadquery as cq
import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_TransitionMode
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell

from app import cad, topology
from test_coincident_sketch_topology import CONSUMED, SHELL, SURVIVING, shared_arc_sketch, solved
from test_reshape_wire_loft_probe import formal_wires_in_connector_order
from test_solver_weld_loft_guards import inputs_unchanged, raw_state
from test_solver_weld_references import expected_sources, public_case
from test_shared_loft_profile_guard import actual_wire_traversal, endpoint_connection_matrix
from test_shared_wire_feature_topology import sweep_path


def sweep_items(radius=5, length=8, origin=(0, 0, 0), reverse_map=False):
    path = sweep_path("elbow", length)
    path["entities"][0]["end"][1] -= 0.5e-6
    items = [solved(shared_arc_sketch(radius), origin), solved(path, origin)]
    for index, item in enumerate(items):
        item[3]["created_at"] = ("profile-stamp", "path-stamp")[index]
        if reverse_map:
            items[index] = (*item[:4], dict(reversed(list(item[4].items()))))
    return items


def legacy(items):
    world = [item[1][0].copy().moved(cad._plane_for_sketch(item[0], item[2]).location) for item in items]
    shape = cq.Solid.sweep(world[0], [], world[1], True, False)
    assert shape.isValid() and len(shape.Solids()) == 1
    return shape


def material_record(shape, expected, tmp_path):
    assert shape.isValid() and len(shape.Solids()) == 1
    assert shape.Volume() == pytest.approx(expected.Volume(), rel=1e-7)
    for name, value in (("candidate", shape), ("legacy", expected)):
        cq.exporters.export(value, str(tmp_path / f"{name}.step"))
    restored = [cq.importers.importStep(str(tmp_path / f"{name}.step")).val() for name in ("candidate", "legacy")]
    assert all(value.isValid() and len(value.Solids()) == 1 for value in restored)
    native_to_legacy_step = [shape.cut(restored[1]).Volume(), restored[1].cut(shape).Volume()]
    step_difference = [restored[0].cut(restored[1]).Volume(), restored[1].cut(restored[0]).Volume()]
    assert max(*native_to_legacy_step, *step_difference) < cad.EPS
    return {"volume_mm3": shape.Volume(), "legacy_volume_mm3": expected.Volume(),
            "candidate_STEP_volume_mm3": restored[0].Volume(), "legacy_STEP_volume_mm3": restored[1].Volume(),
            "native_to_legacy_STEP_difference_mm3": native_to_legacy_step,
            "STEP_bidirectional_difference_mm3": step_difference,
            "native_raw_legacy_difference_mm3": [shape.cut(expected).Volume(), expected.cut(shape).Volume()]}


def native_sweep_history(items):
    profile_item, path_item = items
    location = cad._plane_for_sketch(path_item[0], path_item[2]).location
    wires, actual, reshape, _ = formal_wires_in_connector_order(path_item[4])
    assert len(wires) == 1 and not wires[0].IsClosed() and wires[0].isValid()
    wire = wires[0]
    reference = path_item[1][0]
    assert endpoint_connection_matrix(actual_wire_traversal(wire)) == endpoint_connection_matrix(actual_wire_traversal(reference))
    assert [edge.wrapped.Orientation() for edge in actual_wire_traversal(wire)] == [
        edge.wrapped.Orientation() for edge in actual_wire_traversal(reference)]
    contributors = {}
    for vertex in {vertex for edge in path_item[4].values() for vertex in edge.Vertices()}:
        target = cq.Shape.cast(reshape.Apply(vertex.wrapped))
        modified = [cq.Shape.cast(item) for item in topology._history_shapes(reshape.History().Modified(vertex.wrapped))]
        assert target in set(wire.Vertices())
        assert target.isSame(vertex) or any(target.isSame(item) for item in modified)
        contributors.setdefault(target, set()).add(vertex)
    assert len(contributors) == 3 and sorted(map(len, contributors.values())) == [1, 1, 2]
    original_shape = cq.Compound.makeCompound(list(path_item[4].values()))
    topology.attach(original_shape, {vertex: ({topology.source_key("path-input", index)}, False)
                                    for index, vertex in enumerate({
                                        vertex for edge in path_item[4].values() for vertex in edge.Vertices()})})
    tracked = topology.history(wire, [original_shape], reshape.History())
    copied = BRepBuilderAPI_Copy(wire.wrapped, False, False)
    path = cq.Shape.cast(copied.Shape())
    copied_actual = {entity: cq.Shape.cast(next(iter(copied.Modified(edge.wrapped)))).moved(location)
                     for entity, edge in actual.items()}
    copied_contributors = {cq.Shape.cast(next(iter(copied.Modified(vertex.wrapped)))).moved(location): originals
                           for vertex, originals in contributors.items()}
    assert set(copied_actual.values()) == set(path.moved(location).Edges())
    assert set(copied_contributors) == set(path.moved(location).Vertices())
    assert not set(path.Vertices()) & set(wire.Vertices())
    traced_path = topology.moved(topology.history(path, [tracked], copied), location)
    assert all(len(topology.entries(traced_path)[vertex][0]) == len(originals)
               and topology.describe(traced_path, vertex)["source_status"] == (
                   "ambiguous" if len(originals) > 1 else "unique")
               for vertex, originals in copied_contributors.items())
    face, profile_actual = topology._profile_face(
        profile_item[4], cad._plane_for_sketch(profile_item[0], profile_item[2]).location, copy_inputs=True)
    assert face.isValid() and not face.innerWires() and set(profile_actual) == set(SURVIVING)
    operation = BRepOffsetAPI_MakePipeShell(path.moved(location).wrapped)
    operation.SetMode(False)
    operation.SetTransitionMode(BRepBuilderAPI_TransitionMode.BRepBuilderAPI_Transformed)
    operation.Add(face.outerWire().wrapped, False, False)
    operation.Build()
    operation.MakeSolid()
    return cq.Shape.cast(operation.Shape()), profile_actual, copied_actual, copied_contributors, operation, traced_path


VARIANTS = [(5, 8, (0, 0, 0), False), (6, 12, (3, -4, 5), True), (7, 10, (-2, 3, 9), False)]


@pytest.mark.parametrize("dimensions", VARIANTS)
def test_actual_open_weld_path_vertices_and_pipe_station_history(dimensions, tmp_path):
    items = sweep_items(*dimensions)
    before = raw_state(items)
    expected = legacy(items)
    shape, profile, path, contributors, operation, traced_path = native_sweep_history(items)
    material = material_record(shape, expected, tmp_path)
    side_faces = {cq.Shape.cast(item) for edge in profile.values()
                  for item in topology._history_shapes(operation.Generated(edge.wrapped))
                  if cq.Shape.cast(item).ShapeType() == "Face"}
    side_edges = {edge for face in side_faces for edge in face.Edges()}
    records = []
    for vertex, originals in contributors.items():
        generated = [cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(vertex.wrapped))]
        station = set(generated) & set(shape.Edges()) & side_edges
        records.append({"input_count": len(originals), "point_mm": vertex.Center().toTuple(),
                        "formal_vertex_source_status": topology.describe(traced_path, vertex)["source_status"],
                        "generated_types": [item.ShapeType() for item in generated],
                        "actual_final_station_edge_count": len(station)})
    unchanged = inputs_unchanged(items, before)
    (tmp_path / "native-sweep-history.json").write_text(json.dumps({
        **material, "raw_inputs_unchanged": unchanged, "stations": records,
        "profile_author_count": len(profile), "path_author_count": len(path),
        "joint_actual_station_history_available": any(
            record["input_count"] == 2 and record["actual_final_station_edge_count"] for record in records),
    }, indent=2) + "\n")
    assert unchanged


@pytest.mark.parametrize("public_case", ["sweep"], indirect=True)
def test_original_public_sweep_recipe_requires_caps_sides_and_ambiguous_joint_station(public_case, tmp_path):
    _, project, report, evidence = public_case
    items = [solved(raw, raw.get("origin", [0, 0, 0])) for raw in project["sketches"]]
    before = raw_state(items)
    paths = [evidence / "product.step", evidence / "legacy.step"]
    original_bytes = [path.read_bytes() for path in paths]
    actual_steps = [cq.importers.importStep(str(path)).val() for path in paths]
    candidate, profile, _, contributors, operation, _ = native_sweep_history(items)
    cq.exporters.export(candidate, str(tmp_path / "formal-public.step"))
    candidate_step = cq.importers.importStep(str(tmp_path / "formal-public.step")).val()
    differences = [[candidate_step.cut(step).Volume(), step.cut(candidate_step).Volume()] for step in actual_steps]
    assert max(number for pair in differences for number in pair) < cad.EPS
    assert all(value.isValid() and len(value.Solids()) == 1 for value in [candidate, candidate_step, *actual_steps])
    unchanged = inputs_unchanged(items, before)
    protected = original_bytes == [path.read_bytes() for path in paths]
    generation = [project["features"][0]["created_at"], *[item["created_at"] for item in project["sketches"]]]
    origin = ["sweep", "weld", "profile", "path", generation]
    joint = next(vertex for vertex, originals in contributors.items() if len(originals) == 2)
    generated = {cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(joint.wrapped))}
    joint_expectations = []
    for entity, edge in profile.items():
        sides = {cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(edge.wrapped))
                 if cq.Shape.cast(item).ShapeType() == "Face"}
        station = generated & {boundary for face in sides for boundary in face.Edges()} & set(candidate.Edges())
        assert len(station) == 1
        joint_expectations.append(topology.source_key(*origin, "entity", entity, "path_vertex", ["continuation", "trajectory"]))
    checks = [{"kind": kind, "source_key": key, "required_status": status,
               "matches": [ref for ref in report["public_references"] if ref["kind"] == kind and key in ref["source_keys"]]}
              for kind, key, status in [*[(kind, key, "unique") for kind, key in expected_sources("sweep", project)],
                                       *[("edge", key, "ambiguous") for key in joint_expectations]]]
    (tmp_path / "formal-public-evidence.json").write_text(json.dumps({
        "original_public_material": report["material"], "candidate_STEP_volume_mm3": candidate_step.Volume(),
        "candidate_to_original_product_and_legacy_STEP_differences_mm3": differences,
        "raw_inputs_unchanged": unchanged, "original_STEP_bytes_protected": protected,
        "actual_joint_station_edges": 4, "expected_source_checks": checks,
    }, indent=2) + "\n")
    assert unchanged and protected
    for check in checks:
        assert len(check["matches"]) == 1, check
        assert check["matches"][0]["source_status"] == check["required_status"]
        assert check["matches"][0]["selectable"]


def test_default_closed_profile_helper_rejects_open_weld_path_without_mutating_input():
    items = sweep_items()
    before = raw_state(items)
    path = items[1]
    with pytest.raises(ValueError, match="closed solver wire"):
        topology._loft_profile_wire(path[4], cq.Location(), solver_wire=path[1][0], vertex_contributors={})
    assert inputs_unchanged(items, before)


@pytest.mark.parametrize("damage", ["equal_volume_different_material", "not_a_solid"])
def test_weld_sweep_candidate_rejection_preserves_actual_recipe_and_raw_inputs(damage, monkeypatch, tmp_path):
    items = sweep_items()
    before, expected = raw_state(items), legacy(items)
    sweep = topology.sweep
    evidence = {"damage": damage, "candidate_calls": 0}

    def damaged(*args, **kwargs):
        candidate = sweep(*args, **kwargs)
        assert candidate.isValid() and len(candidate.Solids()) == 1 and topology.entries(candidate)
        evidence["candidate_calls"] += 1
        if damage == "not_a_solid":
            return candidate.Faces()[0]
        shifted = topology.translated(candidate, (0.25, 0, 0))
        assert shifted.Volume() == pytest.approx(candidate.Volume())
        differences = [shifted.cut(candidate).Volume(), candidate.cut(shifted).Volume()]
        assert min(differences) > cad.EPS
        evidence["actual_candidate_material_change_mm3"] = differences
        return shifted

    monkeypatch.setattr(topology, "sweep", damaged)
    shape = cad._make_feature({"type": "sweep", "feature_id": "weld-sweep", "created_at": "feature-stamp"},
                              {"profile_sketch_id": "profile", "path_sketch_id": "path"}, SHELL,
                              dict(zip(("profile", "path"), items)), [], [], [])
    assert shape.isValid() and len(shape.Solids()) == 1 and not topology.entries(shape)
    for name, value in (("fallback", shape), ("legacy", expected)):
        cq.exporters.export(value, str(tmp_path / f"{name}.step"))
    restored = [cq.importers.importStep(str(tmp_path / f"{name}.step")).val() for name in ("fallback", "legacy")]
    differences = [restored[0].cut(restored[1]).Volume(), restored[1].cut(restored[0]).Volume()]
    assert max(differences) < cad.EPS
    unchanged = inputs_unchanged(items, before)
    (tmp_path / "candidate-guard-evidence.json").write_text(json.dumps({
        **evidence, "raw_inputs_unchanged": unchanged, "STEP_bidirectional_difference_mm3": differences,
        "fallback_STEP_volume_mm3": restored[0].Volume(), "legacy_STEP_volume_mm3": restored[1].Volume(),
    }, indent=2) + "\n")
    assert unchanged
    assert evidence["candidate_calls"] == 1, "legacy-only output does not verify the new candidate material rejection"
