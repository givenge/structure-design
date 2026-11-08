"""Analytic properties of an independently constructed native-Nurbs ellipse prism."""
import io
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace

import cadquery as cq
import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_NurbsConvert
from OCP.BRepGProp import BRepGProp
from OCP.BRepLib import BRepLib
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.BRepTools import BRepTools
from OCP.Geom import Geom_Plane
from OCP.Geom2d import Geom2d_Ellipse
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Ax2d, gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d

from app import cad, topology
from test_coincident_sketch_topology import SHELL, shared_arc_sketch, solved
from test_solver_weld_loft_topology import sections as welded_sections
from test_solver_weld_sweep_topology import sweep_items
from test_solver_weld_topology import weld_item


def _brep(shape):
    stream = io.BytesIO()
    BRepTools.Write_s(shape.wrapped, stream)
    return stream.getvalue()


def _write(directory, name, value):
    (directory / name).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


@pytest.fixture(params=[(10.0, 6.0, 3.0, False), (8.00000004, 8.0, 1.0, False),
                       (8.00000004, 8.0, 1.0, True)],
                ids=["ordinary", "near-circle", "near-circle-placed"])
def ellipse_prism(request, tmp_path):
    a, b, height, placed = request.param
    directory = Path(os.environ.get("EXACT_CAD_PROPERTIES_EVIDENCE_DIR", tmp_path)) / request.node.name
    directory.mkdir(parents=True)
    surface = Geom_Plane(gp_Ax3(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1), gp_Dir(1, 0, 0)))
    pcurve = Geom2d_Ellipse(gp_Ax2d(gp_Pnt2d(0, 0), gp_Dir2d(1, 0)), a, b)
    source = cq.Wire.assembleEdges([cq.Edge(BRepBuilderAPI_MakeEdge(pcurve, surface).Edge())])
    assert BRepLib.BuildCurves3d_s(source.wrapped)
    source_before = _brep(source)
    convert = BRepBuilderAPI_NurbsConvert(source.wrapped, True)
    assert convert.IsDone()
    wire = cq.Shape.cast(convert.Shape())
    assert wire.ShapeType() == "Wire" and wire.Edges()[0].geomType() == "BSPLINE"
    face = cq.Face(BRepBuilderAPI_MakeFace(surface, wire.wrapped, True).Face())
    shape = cq.Shape.cast(BRepPrimAPI_MakePrism(face.wrapped, cq.Vector(0, 0, height).wrapped, True).Shape())
    assert _brep(source) == source_before
    (directory / "source-wire.brep").write_bytes(source_before)
    (directory / "converted-wire.brep").write_bytes(_brep(wire))

    rotation = [[float(i == j) for j in range(3)] for i in range(3)]
    translation = [0.0, 0.0, 0.0]
    if placed:
        axis, angle = [1 / math.sqrt(14), 2 / math.sqrt(14), 3 / math.sqrt(14)], math.radians(31)
        cross = [[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]]
        rotation = [[math.cos(angle) * (i == j) + (1 - math.cos(angle)) * axis[i] * axis[j]
                     + math.sin(angle) * cross[i][j] for j in range(3)] for i in range(3)]
        translation = [3.0, -4.0, 5.0]
        location = cq.Location(cq.Vector(*translation), cq.Vector(1, 2, 3), 31)
        face, shape = face.moved(location), shape.moved(location)

    volume = math.pi * a * b * height
    diagonal = [volume * (b * b / 4 + height * height / 12),
                volume * (a * a / 4 + height * height / 12), volume * (a * a + b * b) / 4]
    expected = {"volume_mm3": volume,
                "center_of_mass_mm": [translation[i] + rotation[i][2] * height / 2 for i in range(3)],
                "inertia_tensor_mm5": [[sum(rotation[i][k] * diagonal[k] * rotation[j][k] for k in range(3))
                                        for j in range(3)] for i in range(3)],
                "face_area_mm2": math.pi * a * b, "face_centroid_mm": translation}
    assert face.isValid() and shape.isValid() and len(shape.Solids()) == 1
    cq.exporters.export(shape, str(directory / "prism.step"))
    _write(directory, "author.json", {"a_mm": a, "b_mm": b, "height_mm": height, "placed": placed,
                                     "expected": expected})
    return face, shape, expected, directory


def test_native_nurbs_prism_part_properties_match_analytic_volume_centroid_and_inertia(ellipse_prism):
    _, shape, expected, directory = ellipse_prism
    # Verify the native control geometry before attributing a failure to production property callers.
    control = GProp_GProps()
    error_estimate = BRepGProp.VolumePropertiesGK_s(shape.wrapped, control, 1e-12, False, False, True, True, False)
    matrix = control.MatrixOfInertia()
    control_values = {"volume_mm3": control.Mass(), "center_of_mass_mm": list(control.CentreOfMass().Coord()),
                      "inertia_tensor_mm5": [[matrix.Value(i, j) for j in range(1, 4)] for i in range(1, 4)],
                      "relative_error_estimate": error_estimate}
    _write(directory, "native-control.json", control_values)
    assert error_estimate >= 0
    assert abs(control_values["volume_mm3"] - expected["volume_mm3"]) <= 1e-8
    assert max(abs(control_values["center_of_mass_mm"][i] - expected["center_of_mass_mm"][i]) for i in range(3)) <= 1e-9
    assert max(abs(control_values["inertia_tensor_mm5"][i][j] - expected["inertia_tensor_mm5"][i][j])
               for i in range(3) for j in range(3)) <= 1e-8

    part = cad._part(shape, "ellipse", "Ellipse", "manufactured", ["ellipse"], 1)
    actual = {"volume_mm3": part["volume_mm3"], **part["mass_properties"]}
    errors = {"volume_mm3": abs(actual["volume_mm3"] - expected["volume_mm3"]),
              "centroid_mm": max(abs(actual["center_of_mass_mm"][i] - expected["center_of_mass_mm"][i]) for i in range(3)),
              "inertia_mm5": max(abs(actual["inertia_tensor_mm5"][i][j] - expected["inertia_tensor_mm5"][i][j])
                                 for i in range(3) for j in range(3))}
    _write(directory, "production-part-properties.json", {"actual": actual, "absolute_errors": errors})
    assert errors["volume_mm3"] <= 1e-8 and errors["centroid_mm"] <= 1e-9 and errors["inertia_mm5"] <= 1e-8, errors


def test_native_nurbs_face_signature_matches_analytic_area_and_centroid(ellipse_prism):
    face, _, expected, directory = ellipse_prism
    control = GProp_GProps()
    error_estimate = BRepGProp.SurfaceProperties_s(face.wrapped, control, 1e-12, False)
    control_values = {"area_mm2": control.Mass(), "centroid_mm": list(control.CentreOfMass().Coord()),
                      "relative_error_estimate": error_estimate}
    _write(directory, "native-surface-control.json", control_values)
    assert error_estimate >= 0
    assert abs(control_values["area_mm2"] - expected["face_area_mm2"]) <= 1e-8
    assert max(abs(control_values["centroid_mm"][i] - expected["face_centroid_mm"][i]) for i in range(3)) <= 1e-9

    signature, descriptor = cad._face_topology_signature(face)
    rounded_expected = {"area_mm2": round(expected["face_area_mm2"], 6),
                        "point_mm": [round(value, 6) for value in expected["face_centroid_mm"]]}
    _write(directory, "production-face-signature.json", {"signature": signature, "descriptor": descriptor,
           "expected": rounded_expected, "default_area_mm2": face.Area(), "default_centroid_mm": list(face.Center().toTuple())})
    assert descriptor["area_mm2"] == rounded_expected["area_mm2"]
    assert descriptor["point_mm"] == rounded_expected["point_mm"]


def test_native_properties_preserve_empty_contact_and_repeated_tshape_counts(request, tmp_path):
    box = cq.Solid.makeBox(2, 3, 4)
    empty = cq.Compound.makeCompound([])
    contact = box.intersect(box.translate((2, 0, 0)))
    repeated = cq.Compound.makeCompound([box, box])
    members = list(repeated)
    assert len(members) == 2 and all(member.wrapped.IsSame(box.wrapped) for member in members)
    assert len(repeated.Solids()) == 1
    values = {"empty_volume_mm3": topology.volume(empty), "empty_area_mm2": topology.area(empty),
              "contact_volume_mm3": topology.volume(contact), "repeated_volume_mm3": topology.volume(repeated),
              "repeated_area_mm2": topology.area(repeated)}
    properties = topology.volume_properties(repeated)
    matrix = properties.MatrixOfInertia()
    values.update(centroid_mm=list(properties.CentreOfMass().Coord()),
                  inertia_mm5=[[matrix.Value(i, j) for j in range(1, 4)] for i in range(1, 4)])
    directory = Path(os.environ.get("EXACT_CAD_PROPERTIES_EVIDENCE_DIR", tmp_path)) / request.node.name
    directory.mkdir(parents=True)
    _write(directory, "native-boundaries.json", values)
    cq.exporters.export(repeated, str(directory / "repeated.step"))
    assert values["empty_volume_mm3"] == values["empty_area_mm2"] == values["contact_volume_mm3"] == 0
    assert values["repeated_volume_mm3"] == pytest.approx(48, rel=0, abs=1e-10)
    assert values["repeated_area_mm2"] == pytest.approx(104, rel=0, abs=1e-10)
    assert values["centroid_mm"] == pytest.approx([1, 1.5, 2], rel=0, abs=1e-10)
    assert all(values["inertia_mm5"][i][j] == pytest.approx([100, 80, 52][i] if i == j else 0, rel=0, abs=1e-10)
               for i in range(3) for j in range(3))


@pytest.mark.parametrize("kind", ["volume", "surface"])
@pytest.mark.parametrize("fault", ["negative-error", "nonfinite-error", "nonfinite-mass",
                                  "nonfinite-centroid", "nonfinite-inertia"])
def test_native_properties_reject_bad_error_mass_centroid_and_inertia(monkeypatch, kind, fault, request, tmp_path):
    error = -1.0 if fault == "negative-error" else math.nan if fault == "nonfinite-error" else 0.0
    mass = math.inf if fault == "nonfinite-mass" else 24.0
    centroid = (math.nan, 0.0, 0.0) if fault == "nonfinite-centroid" else (1.0, 1.5, 2.0)
    matrix = [[50.0, 0.0, 0.0], [0.0, 40.0, 0.0], [0.0, 0.0, 26.0]]
    if fault == "nonfinite-inertia":
        matrix[0][1] = math.inf
    properties = SimpleNamespace(Mass=lambda: mass,
        CentreOfMass=lambda: SimpleNamespace(Coord=lambda: centroid),
        MatrixOfInertia=lambda: SimpleNamespace(Value=lambda i, j: matrix[i - 1][j - 1]))
    monkeypatch.setattr(topology, "GProp_GProps", lambda: properties)
    native_name = "VolumePropertiesGK_s" if kind == "volume" else "SurfaceProperties_s"
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(**{native_name: lambda *args: error}))
    with pytest.raises(ValueError, match=f"native {kind} properties failed") as failure:
        getattr(topology, kind + "_properties")(cq.Solid.makeBox(2, 3, 4))
    directory = Path(os.environ.get("EXACT_CAD_PROPERTIES_EVIDENCE_DIR", tmp_path)) / request.node.name
    directory.mkdir(parents=True)
    _write(directory, "native-fault.json", {"kind": kind, "fault": fault, "failure": str(failure.value)})


@pytest.mark.parametrize("property_name", ["volume", "area"], ids=["ray-volume", "channel-area"])
def test_channel_openings_refuse_native_property_failure_instead_of_skipping_patch(monkeypatch, property_name, request, tmp_path):
    boundary = cq.Solid.makeBox(20, 20, 20)
    channel = cq.Solid.makeCylinder(1, 30, cq.Vector(-5, 10, 10), cq.Vector(1, 0, 0))
    final_body = boundary.cut(channel)
    control = cad._channel_port_openings(channel, boundary, final_body)
    assert len(control) == 2
    calls = []

    def reject(shape):
        calls.append(shape.ShapeType())
        raise topology.NativePropertiesError(f"native {property_name} properties failed: injected")

    monkeypatch.setattr(topology, property_name, reject)
    with pytest.raises(topology.NativePropertiesError, match=f"native {property_name} properties failed") as failure:
        cad._channel_port_openings(channel, boundary, final_body)
    assert len(calls) == 1
    directory = Path(os.environ.get("EXACT_CAD_PROPERTIES_EVIDENCE_DIR", tmp_path)) / request.node.name
    directory.mkdir(parents=True)
    _write(directory, "channel-fault.json", {"control_openings": control, "fault": property_name,
           "called_shape_types": calls, "failure": str(failure.value)})
    cq.exporters.export(final_body, str(directory / "channel.step"))


def test_shared_author_area_failure_cannot_become_unproven_history(monkeypatch, request, tmp_path):
    profile = solved(shared_arc_sketch())
    assert cad._authored_edges(profile, face_profile=True) is not None
    calls = []

    def reject_area(shape):
        calls.append(shape.ShapeType())
        raise topology.NativePropertiesError("native surface properties failed: injected")

    monkeypatch.setattr(topology, "area", reject_area)
    with pytest.raises(topology.NativePropertiesError, match="native surface properties failed") as failure:
        cad._authored_edges(profile, face_profile=True)
    assert len(calls) == 1
    directory = Path(os.environ.get("EXACT_CAD_PROPERTIES_EVIDENCE_DIR", tmp_path)) / request.node.name
    directory.mkdir(parents=True)
    _write(directory, "shared-author-fault.json", {"called_shape_types": calls, "failure": str(failure.value)})


def _candidate_fault_input(kind):
    feature = {"type": kind, "feature_id": "property-candidate", "created_at": "feature-stamp"}
    if kind == "sweep":
        items = sweep_items()
        return feature, {"profile_sketch_id": "profile", "path_sketch_id": "path"}, dict(zip(("profile", "path"), items))
    if kind == "loft":
        return feature, {"section_sketch_ids": ["bottom", "top"], "ruled": True}, dict(zip(("bottom", "top"), welded_sections()))
    profile = weld_item()
    profile[3]["created_at"] = "profile-stamp"
    return feature, {"sketch_id": "profile", "length": 5, "reverse": False}, {"profile": profile}


@pytest.mark.parametrize("kind", ["sweep", "loft", "extrude"], ids=["sweep", "welded-loft", "welded-prism"])
def test_optional_candidate_refuses_wrapped_native_property_failure_instead_of_legacy(monkeypatch, kind, request, tmp_path):
    feature, parameters, sketches = _candidate_fault_input(kind)
    builder_name = {"sweep": "sweep", "loft": "loft", "extrude": "prism"}[kind]
    builder, volume = getattr(topology, builder_name), topology.volume
    candidates, rejected = [], []

    def actual_candidate(*args, **kwargs):
        shape = builder(*args, **kwargs)
        candidates.append((shape, kwargs))
        return shape

    def reject_candidate_volume(shape):
        if any(shape.wrapped.IsSame(candidate.wrapped) for candidate, _ in candidates):
            rejected.append(shape)
            raise topology.NativePropertiesError("native volume properties failed: injected candidate")
        return volume(shape)

    monkeypatch.setattr(topology, builder_name, actual_candidate)
    monkeypatch.setattr(topology, "volume", reject_candidate_volume)
    with pytest.raises(cad.GeometryFailure, match="native volume properties failed") as failure:
        cad._make_feature(feature, parameters, SHELL, sketches, [], [], [])
    assert len(candidates) == len(rejected) == 1
    shape, options = candidates[0]
    assert shape.isValid() and len(shape.Solids()) == 1
    marker = {"sweep": "solver_path_wire", "loft": "welded_profiles", "extrude": "solver_wire"}[kind]
    assert options.get(marker) is not None
    assert failure.value.feature_id == feature["feature_id"]
    assert isinstance(failure.value.__cause__, topology.NativePropertiesError)
    directory = Path(os.environ.get("EXACT_CAD_PROPERTIES_EVIDENCE_DIR", tmp_path)) / request.node.name
    directory.mkdir(parents=True)
    _write(directory, "candidate-fault.json", {"kind": kind, "candidate_volume_mm3": volume(shape),
           "feature_id": failure.value.feature_id, "failure": str(failure.value),
           "cause_type": type(failure.value.__cause__).__name__, "actual_candidate_count": len(candidates),
           "failed_candidate_count": len(rejected), "actual_solver_marker": marker})
    cq.exporters.export(shape, str(directory / "candidate.step"))


def test_formal_shared_loft_native_property_failure_cannot_become_legacy(monkeypatch, request, tmp_path):
    items = [solved(shared_arc_sketch(), origin=(0, 0, z)) for z in (0, 8)]
    for index, item in enumerate(items):
        item[3].update(sketch_id=("bottom", "top")[index], created_at=("bottom-stamp", "top-stamp")[index])
        assert cad._authored_edges(item) is None
    feature = {"type": "loft", "feature_id": "formal-shared", "created_at": "feature-stamp"}
    parameters = {"section_sketch_ids": ["bottom", "top"], "ruled": True}
    loft, volume = topology.loft, topology.volume
    in_builder, shared_calls, rejected = False, [], []

    def actual_shared_loft(*args, **kwargs):
        nonlocal in_builder
        shared_calls.append(kwargs.get("shared_profiles"))
        in_builder = True
        try:
            return loft(*args, **kwargs)
        finally:
            in_builder = False

    def reject_builder_volume(shape):
        if in_builder:
            rejected.append(shape)
            raise topology.NativePropertiesError("native volume properties failed: injected formal loft")
        return volume(shape)

    monkeypatch.setattr(topology, "loft", actual_shared_loft)
    monkeypatch.setattr(topology, "volume", reject_builder_volume)
    with pytest.raises(topology.NativePropertiesError, match="native volume properties failed") as failure:
        cad._make_feature(feature, parameters, SHELL, dict(zip(("bottom", "top"), items)), [], [], [])
    assert shared_calls == [[True, True]] and len(rejected) == 1
    directory = Path(os.environ.get("EXACT_CAD_PROPERTIES_EVIDENCE_DIR", tmp_path)) / request.node.name
    directory.mkdir(parents=True)
    _write(directory, "formal-shared-loft-fault.json", {"shared_profiles": shared_calls[0],
           "failed_shape_type": rejected[0].ShapeType(), "failure": str(failure.value)})
    cq.exporters.export(rejected[0], str(directory / "failed-property-input.step"))
