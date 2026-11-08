import io
import json
import math
import os
from pathlib import Path

import cadquery as cq
import pytest
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools
from OCP.Geom import Geom_Ellipse
from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve, GeomAPI_ProjectPointOnSurf
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_VERTEX
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from app import cad, topology
from app.sketch_solver import solve_sketch


FID, ENTITY = "exact-loft", "ellipse"
BIRTH = "2026-11-08T00:01:00Z"
CASES = [
    pytest.param([(10, 6, 0, 0, 0), (10, 6, 0, 0, 1)], True, id="normal-ruled"),
    pytest.param([(8.00000004, 8, 0, 0, 0), (8.00000004, 8, 0, 0, 1)], True, id="near-circle-ruled"),
    pytest.param([(10, 6, 0, 0, 0), (12, 8, 2, -1, 2)], True, id="different-sections-ruled"),
    pytest.param([(10, 6, 0, 0, 0), (10, 6, 0, 0, .5), (10, 6, 0, 0, 1)], False,
                 id="three-sections-nonruled"),
]


def brep_bytes(shape):
    stream = io.BytesIO()
    BRepTools.Write_s(shape.wrapped, stream)
    return stream.getvalue()


def record(directory, name, value):
    (directory / name).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def evidence_directory(tmp_path, name):
    root = os.environ.get("EXACT_ELLIPSE_LOFT_EVIDENCE")
    directory = Path(root) / name if root else tmp_path
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def section(index, parameters, *, plane="XY", origin=None):
    a, b, x, y, z = parameters
    raw = {"sketch_id": f"section-{index}", "name": f"section-{index}", "plane": plane,
           "origin": list(origin) if origin is not None else [0, 0, z],
           "created_at": f"2026-11-08T00:00:0{index}Z",
           "entities": [{"entity_id": ENTITY, "type": "ellipse", "center": [x, y],
                         "major_radius": a, "minor_radius": b, "rotation_degrees": 0,
                         "construction": False}], "constraints": []}
    report, wires, authors = solve_sketch(raw, return_entity_edges=True)
    assert len(wires) == 1 and wires[0].IsClosed() and list(authors) == [ENTITY]
    author = authors[ENTITY]
    assert author.geomType() == "ELLIPSE" and author.IsClosed() and len(author.Vertices()) == 1
    assert BRep_Tool.Range_s(author.wrapped) == (0, math.tau)
    return report, wires, report["origin"], raw, authors


def author_at_z(parameters, z):
    first, last = parameters[0], parameters[-1]
    fraction = (z - first[4]) / (last[4] - first[4])
    a, b, x, y = [start + fraction * (end - start) for start, end in zip(first[:4], last[:4])]
    return Geom_Ellipse(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1), gp_Dir(1, 0, 0)), a, b)


def support(shape, parameters):
    sides = [face for face in shape.Faces() if face.geomType() != "PLANE"]
    assert len(sides) == 1
    face = sides[0]
    surface = BRep_Tool.Surface_s(face.wrapped)
    adaptor = BRepAdaptor_Surface(face.wrapped)
    bounds = BRepTools.UVBounds_s(face.wrapped)
    forward, reverse = [], []
    for i in range(65):
        theta = math.tau * i / 64
        for j in range(5):
            z = parameters[0][4] + (parameters[-1][4] - parameters[0][4]) * j / 4
            point = author_at_z(parameters, z).Value(theta)
            projection = GeomAPI_ProjectPointOnSurf(point, surface, *bounds, 1e-12)
            assert projection.IsDone() and projection.NbPoints() > 0
            forward.append({"author_theta": theta, "world_z": z,
                            "distance_mm": projection.LowerDistance()})
    for i in range(65):
        for j in range(5):
            u = bounds[0] + (bounds[1] - bounds[0]) * i / 64
            v = bounds[2] + (bounds[3] - bounds[2]) * j / 4
            point = adaptor.Value(u, v)
            projection = GeomAPI_ProjectPointOnCurve(point, author_at_z(parameters, point.Z()), 0, math.tau)
            assert projection.NbPoints() > 0
            reverse.append({"actual_uv": [u, v], "world_point": list(point.Coord()),
                            "distance_mm": projection.LowerDistance()})
    cap_errors = []
    for cap in shape.Faces():
        if cap.geomType() != "PLANE":
            continue
        plane = BRepAdaptor_Surface(cap.wrapped)
        for edge in cap.Edges():
            pcurve = BRepAdaptor_Curve2d(edge.wrapped, cap.wrapped)
            first, last = BRep_Tool.Range_s(edge.wrapped)
            for i in range(65):
                t = first + (last - first) * i / 64
                uv = pcurve.Value(t)
                cap_errors.append(BRepAdaptor_Curve(edge.wrapped).Value(t).Distance(plane.Value(uv.X(), uv.Y())))
    return {"author_to_side": forward, "side_to_author": reverse,
            "maximum_side_error_mm": max(item["distance_mm"] for item in forward + reverse),
            "maximum_cap_pcurve_error_mm": max(cap_errors)}


def properties(shape):
    props = GProp_GProps()
    estimate = BRepGProp.VolumePropertiesGK_s(shape.wrapped, props, 1e-12, True, True, True, True, False)
    matrix = props.MatrixOfInertia()
    return {"volume_mm3": props.Mass(), "centroid_mm": list(props.CentreOfMass().Coord()),
            "inertia_mm5": [[matrix.Value(i, j) for j in range(1, 4)] for i in range(1, 4)],
            "native_relative_estimate": estimate}


def observed_conversions(monkeypatch):
    factory = getattr(topology, "BRepBuilderAPI_NurbsConvert", None)
    conversions = []
    if factory is not None:
        def convert(shape, *args, **kwargs):
            source = cq.Shape.cast(shape)
            originals, before = topology._native_copy_members(source), brep_bytes(source)
            operation = factory(shape, *args, **kwargs)
            conversions.append((source, operation, originals, before))
            return operation
        monkeypatch.setattr(topology, "BRepBuilderAPI_NurbsConvert", convert)
    return conversions


def conversion_proof(conversion):
    source, operation, originals, before = conversion
    converted = cq.Shape.cast(operation.Shape())
    members, mapped, rows = topology._native_copy_members(converted), {}, []
    for parent in originals:
        modified = [cq.Shape.cast(item) for item in topology._history_shapes(operation.Modified(parent.wrapped))]
        actual = [item for item in members if any(item.isSame(descendant) for descendant in modified)]
        child = actual[0] if len(actual) == 1 else None
        if child is not None:
            mapped[parent] = child
        rows.append({"parent_kind": parent.ShapeType(), "modified_count": len(modified),
                     "actual_member_count": len(actual), "generated_count": len(operation.Generated(parent.wrapped)),
                     "same_kind": child is not None and child.ShapeType() == parent.ShapeType(),
                     "isolated": child is not None and not any(child.wrapped.IsPartner(item.wrapped) for item in originals),
                     "orientation_preserved": child is not None and child.wrapped.Orientation() == parent.wrapped.Orientation(),
                     "location_preserved": child is not None and child.wrapped.Location().IsEqual(parent.wrapped.Location())})
    incidence = all({mapped.get(item) for item in topology._native_copy_members(parent, TopAbs_VERTEX)}
                    == set(topology._native_copy_members(child, TopAbs_VERTEX))
                    for parent, child in mapped.items() if parent.ShapeType() == "Edge")
    return converted, mapped, {"members": rows, "source_brep_unchanged": before == brep_bytes(source),
                              "complete_actual_coverage": set(mapped.values()) == set(members),
                              "incidence_preserved": incidence}


def assert_conversion(proof):
    assert proof["source_brep_unchanged"] and proof["complete_actual_coverage"] and proof["incidence_preserved"]
    assert len(proof["members"]) == 2
    assert all(row["modified_count"] == row["actual_member_count"] == 1 and row["generated_count"] == 0
               and row["same_kind"] and row["isolated"] and row["orientation_preserved"] and row["location_preserved"]
               for row in proof["members"])


@pytest.mark.parametrize("parameters,ruled", CASES)
def test_real_single_ellipse_loft_preserves_author_support_inputs_and_history(parameters, ruled, monkeypatch, tmp_path, request):
    directory = evidence_directory(tmp_path, request.node.callspec.id)
    sketches = {f"section-{i}": section(i, p) for i, p in enumerate(parameters)}
    ids = list(sketches)
    inputs = {f"{key}-wire": item[1][0] for key, item in sketches.items()}
    inputs.update({f"{key}-author": item[4][ENTITY] for key, item in sketches.items()})
    before = {key: brep_bytes(shape) for key, shape in inputs.items()}
    for key, data in before.items():
        (directory / (key + "-before.brep")).write_bytes(data)
    native_factory, operations = topology.BRepOffsetAPI_ThruSections, []
    wire_factory, wire_operations = topology.BRepBuilderAPI_MakeWire, []
    profile_factory, profile_calls = topology._profile_wire, []
    conversions = observed_conversions(monkeypatch)

    class ObservedProfileWire:
        def __init__(self, *args, **kwargs):
            self.native = wire_factory(*args, **kwargs)
            self.edge_outputs, self.wire_outputs = [], []
            wire_operations.append(self)

        def Add(self, edge):
            self.added = cq.Shape.cast(edge)
            self.native.Add(edge)

        def Edge(self):
            edge = cq.Shape.cast(self.native.Edge())
            self.edge_outputs.append((self.added, edge))
            return edge.wrapped

        def Wire(self):
            wire = cq.Wire(self.native.Wire())
            self.wire_outputs.append(wire)
            return wire.wrapped

        def __getattr__(self, name):
            return getattr(self.native, name)

    def observed_profile(entity_edges, location, **kwargs):
        start = len(wire_operations)
        wire, actual = profile_factory(entity_edges, location, **kwargs)
        profile_calls.append((location, wire, actual, wire_operations[start:]))
        return wire, actual

    class ObservedLoft:
        def __init__(self, *args, **kwargs):
            self.native, self.wires = native_factory(*args, **kwargs), []
            operations.append(self)

        def AddWire(self, wire):
            self.wires.append(cq.Wire(wire))
            self.native.AddWire(wire)

        def __getattr__(self, name):
            return getattr(self.native, name)

    monkeypatch.setattr(topology, "BRepBuilderAPI_MakeWire", ObservedProfileWire)
    monkeypatch.setattr(topology, "_profile_wire", observed_profile)
    monkeypatch.setattr(topology, "BRepOffsetAPI_ThruSections", ObservedLoft)
    feature = {"feature_id": FID, "type": "loft", "created_at": BIRTH}
    shell = {"length": 100, "width": 100, "height": 100, "wall_thickness": 2, "floor_thickness": 2}
    shape = cad._make_feature(feature, {"section_sketch_ids": ids, "ruled": ruled}, shell, sketches, [], [], [])
    conversion_rows, conversion_maps = [], []
    for index, conversion in enumerate(conversions):
        converted, mapped, proof = conversion_proof(conversion)
        original = sketches[ids[index]][4][ENTITY]
        profiles = [profile for profile in profile_calls if conversion[0].isSame(profile[1])]
        construction = [(parent, edge, location, actual) for location, wire, actual, builders in profiles
                        for operation in builders
                        if any(wire.isSame(native_wire.moved(location)) for native_wire in operation.wire_outputs)
                        for parent, edge in operation.edge_outputs]
        proof["actual_profile_call_count"] = len(profiles)
        proof["actual_construction_output_count"] = len(construction)
        proof["original_author_is_actual_add_input"] = all(original.isSame(parent) for parent, *_ in construction)
        proof["construction_edge_is_actual_returned_edge"] = all(
            any(edge.moved(location).isSame(item) for item in actual.values())
            for _, edge, location, actual in construction)
        proof["construction_edge_is_actual_conversion_parent"] = all(
            any(edge.moved(location).isSame(parent) for parent in mapped if parent.ShapeType() == "Edge")
            for _, edge, location, _ in construction)
        proof["returned_actual_edges_are_conversion_parents"] = all(
            any(edge.isSame(parent) for parent in mapped if parent.ShapeType() == "Edge")
            for _, _, actual, _ in profiles for edge in actual.values())
        proof["construction_vertices_are_actual_conversion_parents"] = all(
            any(vertex.moved(location).isSame(parent) for parent in mapped if parent.ShapeType() == "Vertex")
            for _, edge, location, _ in construction for vertex in edge.Vertices())
        added = operations[0].wires[index]
        proof["converted_is_actual_added_wire"] = converted.isSame(added)
        proof["mapped_are_actual_added_members"] = all(any(child.isSame(member) for member in topology._native_copy_members(added))
                                                       for child in mapped.values())
        conversion_rows.append(proof)
        conversion_maps.append(mapped)
    unchanged = {key: before[key] == brep_bytes(item) for key, item in inputs.items()}
    for key, item in inputs.items():
        (directory / (key + "-after-feature.brep")).write_bytes(brep_bytes(item))
    (directory / "loft.brep").write_bytes(brep_bytes(shape))
    support_report = support(shape, parameters)
    generation = [BIRTH, *[item[3]["created_at"] for item in sketches.values()]]
    cap_roles, boundary_roles, cap_bindings = {}, {}, {}
    for role, index in (("start", 0), ("end", len(ids) - 1)):
        origin = ["loft", FID, ids[index], [BIRTH, generation[index + 1]]]
        cap_roles[role], cap = topology.resolve(shape, "face", topology.source_key(*origin, "cap", role))
        boundary_roles[role], boundary = topology.resolve(shape, "edge", topology.source_key(
            *origin, "section", ids[index], "entity", ENTITY, "boundary"))
        cap_bindings[role] = {"geometry_type": cap.geomType() if cap else None,
                              "station_z_error_mm": abs(BRepAdaptor_Surface(cap.wrapped).Plane().Location().Z() - parameters[index][4])
                              if cap and cap.geomType() == "PLANE" else None,
                              "own_boundary_is_on_cap": cap is not None and boundary in cap.Edges()}
    cap_boundary_keys = [topology.source_key("loft", FID, ids[index], [BIRTH, generation[index + 1]],
                         "section", ids[index], "entity", ENTITY, "boundary") for index in (0, len(ids) - 1)]
    cap_boundaries = [topology.resolve(shape, "edge", key)[1] for key in cap_boundary_keys]
    seam_statuses = [topology.describe(shape, edge)["source_status"] for edge in shape.Edges()
                     if edge not in cap_boundaries]
    vertex_statuses = [topology.describe(shape, vertex)["source_status"] for vertex in shape.Vertices()]
    authors = sorted((key, ENTITY) for key in ids)
    side_role = (["segment", [ids[0], ids[1], ENTITY], authors] if ruled else ["generated", "Face", authors])
    side_status, side = topology.resolve(shape, "face", topology.source_key("loft", FID, ids, generation, *side_role))
    history_rows = []
    for operation in operations:
        raw_output = cq.Shape.cast(operation.Shape())
        members = topology._native_copy_members(raw_output)
        for index, wire in enumerate(operation.wires):
            for parent in wire.Edges() + wire.Vertices():
                generated = [cq.Shape.cast(item) for item in topology._history_shapes(operation.Generated(parent.wrapped))]
                ancestors = [original for original, child in conversion_maps[index].items() if parent.isSame(child)]
                final_targets = [side] if parent.ShapeType() == "Edge" else [edge for edge in shape.Edges()
                                                                                 if edge not in cap_boundaries]
                history_rows.append({"section": index, "parent_kind": parent.ShapeType(),
                                     "actual_modified_parent_count": len(ancestors),
                                     "generated_count": len(generated),
                                     "generated_kinds": [item.ShapeType() for item in generated],
                                     "actual_members": [any(item.isSame(member) for member in members) for item in generated],
                                     "matches_final_side_or_seam": [any(item.isSame(target) for target in final_targets)
                                                                     for item in generated]})
    a0, b0 = parameters[0][:2]
    da, db = parameters[-1][0] - a0, parameters[-1][1] - b0
    author_volume = math.pi * (parameters[-1][4] - parameters[0][4]) * (a0 * b0 + (a0 * db + b0 * da) / 2 + da * db / 3)
    memory_properties = properties(shape)
    step = directory / "loft.step"
    cq.exporters.export(shape, str(step))
    step_bytes = step.read_bytes()
    restored = cad._valid(cq.importers.importStep(str(step)).val(), "exact-loft-readback")
    step_support, step_properties = support(restored, parameters), properties(restored)
    final_unchanged = {key: before[key] == brep_bytes(item) for key, item in inputs.items()}
    row = {"parameters": parameters, "ruled": ruled, "valid": shape.isValid(), "solids": len(shape.Solids()),
           "input_brep_unchanged_after_feature": unchanged, "input_brep_unchanged_final": final_unchanged,
           "cap_roles": cap_roles, "boundary_roles": boundary_roles, "cap_bindings": cap_bindings,
           "side_role_status": side_status,
           "native_loft_count": len(operations), "native_generated": history_rows,
           "native_conversions": conversion_rows, "seam_source_statuses": seam_statuses,
           "vertex_source_statuses": vertex_statuses,
           "sources": [{"kind": item.ShapeType(), "keys": sorted(keys), "uncertain": uncertain}
                       for item, (keys, uncertain) in topology.entries(shape).items()],
           "support": support_report, "author_volume_mm3": author_volume, "memory_properties": memory_properties,
           "step_support": step_support, "step_properties": step_properties, "step_bytes_unchanged": step_bytes == step.read_bytes()}
    record(directory, "result.json", row)

    assert support_report["maximum_side_error_mm"] <= 1e-9
    assert all(unchanged.values()) and all(final_unchanged.values())
    assert support_report["maximum_cap_pcurve_error_mm"] <= 1e-9
    assert shape.isValid() and len(shape.Solids()) == 1
    assert cap_roles == boundary_roles == {"start": "unique", "end": "unique"}
    assert all(binding["geometry_type"] == "PLANE" and binding["station_z_error_mm"] <= 1e-9
               and binding["own_boundary_is_on_cap"] for binding in cap_bindings.values())
    assert side_status == "unique" and side.geomType() != "PLANE"
    assert topology.entries(shape) and set(topology.entries(shape)) <= set(topology._native_copy_members(shape))
    assert len(conversion_rows) == len(ids)
    for proof in conversion_rows:
        assert_conversion(proof)
        assert proof["actual_profile_call_count"] == proof["actual_construction_output_count"] == 1
        assert proof["original_author_is_actual_add_input"] and proof["construction_edge_is_actual_returned_edge"]
        assert proof["construction_edge_is_actual_conversion_parent"]
        assert proof["returned_actual_edges_are_conversion_parents"]
        assert proof["construction_vertices_are_actual_conversion_parents"]
        assert proof["converted_is_actual_added_wire"] and proof["mapped_are_actual_added_members"]
    assert seam_statuses and all(status == "untracked" for status in seam_statuses + vertex_statuses)
    assert len(operations) == 1 and operations[0].IsDone() and len(operations[0].wires) == len(ids)
    assert len(history_rows) == 2 * len(ids)
    assert all(row["actual_modified_parent_count"] == row["generated_count"] == 1
               and all(row["actual_members"]) and all(row["matches_final_side_or_seam"]) and row["generated_kinds"] ==
               (["Face"] if row["parent_kind"] == "Edge" else ["Edge"]) for row in history_rows)
    assert all(math.isfinite(p["native_relative_estimate"]) and p["native_relative_estimate"] >= 0
               for p in (memory_properties, step_properties))
    assert abs(memory_properties["volume_mm3"] - author_volume) <= 1e-8
    assert restored.isValid() and len(restored.Solids()) == 1 and row["step_bytes_unchanged"]
    assert step_support["maximum_side_error_mm"] <= 1e-9 and step_support["maximum_cap_pcurve_error_mm"] <= 1e-9
    assert abs(step_properties["volume_mm3"] - author_volume) <= 1e-8


def test_located_full_ellipse_profile_preserves_native_modified_history(monkeypatch, tmp_path):
    directory = evidence_directory(tmp_path, "located-profile")
    item = section(0, (10, 6, 2, -1, 0), plane="XZ", origin=(3, 4, 5))
    location = cad._plane_for_sketch(item[0], item[2]).location
    wire, actual = topology._profile_wire(item[4], location)
    originals = [item[1][0], item[4][ENTITY], wire]
    before = [brep_bytes(shape) for shape in originals]
    for index, data in enumerate(before):
        (directory / f"original-{index}-before.brep").write_bytes(data)
    conversions = observed_conversions(monkeypatch)
    converted, mapped = topology._nurbs_loft_profile(wire, actual)
    _, native_mapped, proof = conversion_proof(conversions[0])
    proof["returned_entity_is_actual_modified"] = mapped[ENTITY].isSame(native_mapped[actual[ENTITY]])
    reference = Geom_Ellipse(gp_Ax2(gp_Pnt(5, 4, 4), gp_Dir(0, -1, 0), gp_Dir(1, 0, 0)), 10, 6)
    curve = BRepAdaptor_Curve(mapped[ENTITY].wrapped)
    errors = []
    for i in range(65):
        point = curve.Value(curve.FirstParameter() + (curve.LastParameter() - curve.FirstParameter()) * i / 64)
        projection = GeomAPI_ProjectPointOnCurve(point, reference, 0, math.tau)
        assert projection.NbPoints() > 0
        errors.append(projection.LowerDistance())
        projection = GeomAPI_ProjectPointOnCurve(reference.Value(math.tau * i / 64), curve.BSpline(),
                                                curve.FirstParameter(), curve.LastParameter())
        assert projection.NbPoints() > 0
        errors.append(projection.LowerDistance())
    for index, original in enumerate(originals):
        (directory / f"original-{index}-after.brep").write_bytes(brep_bytes(original))
    (directory / "converted.brep").write_bytes(brep_bytes(converted))
    record(directory, "result.json", {"plane": "XZ", "origin": [3, 4, 5], "author_center_mm": [5, 4, 4],
                                       "author_normal": [0, -1, 0], "conversion": proof,
                                       "maximum_author_support_error_mm": max(errors)})
    assert len(conversions) == 1 and converted.isValid()
    assert_conversion(proof)
    assert proof["returned_entity_is_actual_modified"]
    assert max(errors) <= 1e-9
    assert before == [brep_bytes(shape) for shape in originals]


@pytest.mark.parametrize("fault", ["duplicate-modified", "foreign-modified"])
def test_full_ellipse_conversion_rejects_false_native_history(fault, monkeypatch, tmp_path):
    directory = evidence_directory(tmp_path, fault)
    item = section(0, (8.00000004, 8, 0, 0, 0))
    wire, actual = topology._profile_wire(item[4], cq.Location())
    before = [brep_bytes(shape) for shape in (wire, item[1][0], item[4][ENTITY])]
    for index, data in enumerate(before):
        (directory / f"original-{index}-before.brep").write_bytes(data)
    factory = topology.BRepBuilderAPI_NurbsConvert

    class FalseHistory:
        def __init__(self, *args, **kwargs):
            self.native = factory(*args, **kwargs)

        def Modified(self, shape):
            modified = list(topology._history_shapes(self.native.Modified(shape)))
            if shape.ShapeType() == actual[ENTITY].wrapped.ShapeType():
                return modified * 2 if fault == "duplicate-modified" else [cq.Shape.cast(modified[0]).copy().wrapped]
            return modified

        def __getattr__(self, name):
            return getattr(self.native, name)

    monkeypatch.setattr(topology, "BRepBuilderAPI_NurbsConvert", FalseHistory)
    with pytest.raises(ValueError, match="unique actual Modified descendant") as rejected:
        topology._nurbs_loft_profile(wire, actual)
    unchanged = before == [brep_bytes(shape) for shape in (wire, item[1][0], item[4][ENTITY])]
    for index, original in enumerate((wire, item[1][0], item[4][ENTITY])):
        (directory / f"original-{index}-after.brep").write_bytes(brep_bytes(original))
    record(directory, "result.json", {"fault": fault, "error": str(rejected.value), "original_inputs_unchanged": unchanged})
    assert unchanged


def test_full_ellipse_gate_rejects_an_unrelated_actual_edge(monkeypatch, tmp_path):
    directory = evidence_directory(tmp_path, "unrelated-actual")
    item = section(0, (10, 6, 0, 0, 0))
    wire, actual = topology._profile_wire(item[4], cq.Location())
    unrelated = {ENTITY: actual[ENTITY].copy()}
    assert unrelated[ENTITY].geomType() == "ELLIPSE" and not unrelated[ENTITY].isSame(actual[ENTITY])
    before = [brep_bytes(shape) for shape in (wire, item[1][0], item[4][ENTITY], unrelated[ENTITY])]
    def forbidden_conversion(*args, **kwargs):
        raise AssertionError("mismatched wire and author must be rejected before native conversion")
    monkeypatch.setattr(topology, "BRepBuilderAPI_NurbsConvert", forbidden_conversion)
    assert not topology._full_ellipse_profile((wire, unrelated))
    with pytest.raises(ValueError, match="one complete source ellipse") as rejected:
        topology._nurbs_loft_profile(wire, unrelated)
    unchanged = before == [brep_bytes(shape) for shape in (wire, item[1][0], item[4][ENTITY], unrelated[ENTITY])]
    record(directory, "result.json", {"error": str(rejected.value), "same_native_type": True,
                                       "actual_is_same": False, "inputs_brep_unchanged": unchanged})
    assert unchanged
