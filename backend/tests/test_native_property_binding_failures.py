"""Prepared RED/acceptance tests; execution belongs to a stable backend epoch."""
from types import SimpleNamespace

import cadquery as cq
import pytest
from OCP.Standard import Standard_ConstructionError

from app import cad, topology
from test_exact_cad_properties import _candidate_fault_input
from test_coincident_sketch_topology import SHELL


PROPERTY_APIS = [
    pytest.param("volume_properties", "VolumePropertiesGK_s", (1e-12, False, True, True, True, False), id="full-volume"),
    pytest.param("volume", "VolumePropertiesGK_s", (1e-12, False, True, False, False, False), id="scalar-volume"),
    pytest.param("surface_properties", "SurfaceProperties_s", (1e-12, False), id="surface"),
]


@pytest.fixture(params=[RuntimeError, Standard_ConstructionError], ids=["python-runtime", "native-ocp-construction"])
def binding_failure(request):
    # This OCP exception is directly constructible; zero gp_Dir also raises it natively.
    return request.param("raw native property operation failed")


@pytest.mark.parametrize("property_name,native_name,config", PROPERTY_APIS)
def test_native_integral_exception_is_normalized_once_with_original_cause(
        monkeypatch, binding_failure, property_name, native_name, config):
    shape = cq.Solid.makeBox(2, 3, 4)
    calls = []

    def rejected(*args):
        calls.append(args[2:])
        raise binding_failure

    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(**{native_name: rejected}))
    with pytest.raises(topology.NativePropertiesError, match="native .* properties failed") as failure:
        getattr(topology, property_name)(shape)
    assert failure.value.__cause__ is binding_failure
    assert calls == [config]


@pytest.mark.parametrize("property_name,native_name,config", PROPERTY_APIS)
def test_native_properties_constructor_exception_is_normalized_without_integral_retry(
        monkeypatch, binding_failure, property_name, native_name, config):
    shape = cq.Solid.makeBox(2, 3, 4)
    constructed, integrated = [], []

    def rejected_constructor():
        constructed.append(None)
        raise binding_failure

    def observed_integral(*args):
        integrated.append(args[2:])
        return 0.

    monkeypatch.setattr(topology, "GProp_GProps", rejected_constructor)
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(**{native_name: observed_integral}))
    with pytest.raises(topology.NativePropertiesError, match="native .* properties failed") as failure:
        getattr(topology, property_name)(shape)
    assert failure.value.__cause__ is binding_failure
    assert constructed == [None] and integrated == []


@pytest.mark.parametrize("property_name,native_name,config,getter", [
    pytest.param("volume_properties", "VolumePropertiesGK_s", (1e-12, False, True, True, True, False), "MatrixOfInertia", id="full-volume-matrix"),
    pytest.param("volume", "VolumePropertiesGK_s", (1e-12, False, True, False, False, False), "Mass", id="scalar-volume-mass"),
    pytest.param("surface_properties", "SurfaceProperties_s", (1e-12, False), "CentreOfMass", id="surface-center"),
])
def test_native_result_getter_exception_is_normalized_without_reintegrating(
        monkeypatch, binding_failure, property_name, native_name, config, getter):
    shape = cq.Solid.makeBox(2, 3, 4)
    properties = SimpleNamespace(
        Mass=lambda: 24.,
        CentreOfMass=lambda: SimpleNamespace(Coord=lambda: (1., 1.5, 2.)),
        MatrixOfInertia=lambda: SimpleNamespace(Value=lambda row, column: 2. if row == column else 0.))
    calls, getter_calls = [], []

    def rejected_getter():
        getter_calls.append(getter)
        raise binding_failure

    def observed_integral(*args):
        calls.append(args[2:])
        return 0.

    monkeypatch.setattr(properties, getter, rejected_getter)
    monkeypatch.setattr(topology, "GProp_GProps", lambda: properties)
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(**{native_name: observed_integral}))
    with pytest.raises(topology.NativePropertiesError, match="native .* properties failed") as failure:
        getattr(topology, property_name)(shape)
    assert failure.value.__cause__ is binding_failure
    assert calls == [config] and getter_calls == [getter]


@pytest.mark.parametrize("property_name,interruption_type", [
    pytest.param("volume", KeyboardInterrupt, id="scalar-keyboard-interrupt"),
    pytest.param("volume_properties", SystemExit, id="full-volume-system-exit"),
])
def test_native_control_flow_interruption_is_not_normalized(monkeypatch, property_name, interruption_type):
    shape = cq.Solid.makeBox(2, 3, 4)
    interruption = interruption_type("stop native properties")
    calls = []

    def interrupted(*args):
        calls.append(args[2:])
        raise interruption

    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(VolumePropertiesGK_s=interrupted))
    with pytest.raises(interruption_type) as failure:
        getattr(topology, property_name)(shape)
    assert failure.value is interruption and len(calls) == 1


@pytest.mark.parametrize("kind", ["sweep", "loft", "extrude"], ids=["sweep", "welded-loft", "welded-prism"])
def test_raw_candidate_integral_failure_cannot_return_legacy_material(
        monkeypatch, binding_failure, kind):
    feature, parameters, sketches = _candidate_fault_input(kind)
    builder_name = {"sweep": "sweep", "loft": "loft", "extrude": "prism"}[kind]
    builder, native = getattr(topology, builder_name), topology.BRepGProp
    candidates, rejected = [], []

    def actual_candidate(*args, **kwargs):
        shape = builder(*args, **kwargs)
        candidates.append((shape, kwargs))
        return shape

    def rejected_integral(shape, properties, *config):
        if any(shape.IsSame(candidate.wrapped) for candidate, _ in candidates):
            rejected.append(config)
            raise binding_failure
        return native.VolumePropertiesGK_s(shape, properties, *config)

    monkeypatch.setattr(topology, builder_name, actual_candidate)
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(
        VolumePropertiesGK_s=rejected_integral, SurfaceProperties_s=native.SurfaceProperties_s))
    with pytest.raises(cad.GeometryFailure, match="native volume properties failed") as failure:
        cad._make_feature(feature, parameters, SHELL, sketches, [], [], [])
    assert len(candidates) == 1
    assert rejected == [(1e-12, False, True, False, False, False)]
    candidate, options = candidates[0]
    assert candidate.isValid() and len(candidate.Solids()) == 1
    marker = {"sweep": "solver_path_wire", "loft": "welded_profiles", "extrude": "solver_wire"}[kind]
    assert options.get(marker) is not None
    assert failure.value.feature_id == feature["feature_id"]
    assert isinstance(failure.value.__cause__, topology.NativePropertiesError)
    assert failure.value.__cause__.__cause__ is binding_failure


@pytest.mark.parametrize("property_name", ["volume", "area"], ids=["ray-volume", "channel-area"])
def test_raw_channel_integral_failure_cannot_skip_a_real_opening(
        monkeypatch, binding_failure, property_name):
    boundary = cq.Solid.makeBox(20, 20, 20)
    channel = cq.Solid.makeCylinder(1, 30, cq.Vector(-5, 10, 10), cq.Vector(1, 0, 0))
    final_body = boundary.cut(channel)
    assert len(cad._channel_port_openings(channel, boundary, final_body)) == 2
    native = topology.BRepGProp
    calls = []

    def rejected_integral(*args):
        calls.append(args[2:])
        raise binding_failure

    methods = {"VolumePropertiesGK_s": native.VolumePropertiesGK_s,
               "SurfaceProperties_s": native.SurfaceProperties_s}
    native_name = "VolumePropertiesGK_s" if property_name == "volume" else "SurfaceProperties_s"
    methods[native_name] = rejected_integral
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(**methods))
    with pytest.raises(topology.NativePropertiesError, match="native .* properties failed") as failure:
        cad._channel_port_openings(channel, boundary, final_body)
    assert failure.value.__cause__ is binding_failure
    expected = (1e-12, False, True, False, False, False) if property_name == "volume" else (1e-12, False)
    assert calls == [expected]
