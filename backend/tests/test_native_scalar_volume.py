import math
from types import SimpleNamespace
import cadquery as cq
import pytest
from app import topology
from test_exact_cad_properties import ellipse_prism


@pytest.mark.parametrize("name", ["box", "cylinder", "cone", "sphere", "torus"])
def test_scalar_volume_matches_full_native_mass_with_same_point_epsilon_and_spans(name, monkeypatch):
    shapes = {"box": lambda: cq.Solid.makeBox(6, 4, 2),
              "cylinder": lambda: cq.Solid.makeCylinder(3, 4),
              "cone": lambda: cq.Solid.makeCone(3, 0, 4),
              "sphere": lambda: cq.Solid.makeSphere(3, angleDegrees1=-90, angleDegrees2=90),
              "torus": lambda: cq.Solid.makeTorus(5, 1.2)}
    expected = {"box": 48., "cylinder": 36 * math.pi, "cone": 12 * math.pi,
                "sphere": 36 * math.pi, "torus": 2 * math.pi ** 2 * 5 * 1.2 ** 2}
    shape = shapes[name]().rotate((0, 0, 0), (0, 1, 0), 37).translate((7, -5, 3))
    full = topology.volume_properties(shape)
    calls = []
    native = topology.BRepGProp
    def observed(*args):
        calls.append(args[2:])
        return native.VolumePropertiesGK_s(*args)
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(VolumePropertiesGK_s=observed))
    actual = topology.volume(shape)
    assert calls == [(1e-12, False, True, False, False, False)]
    assert abs(actual - expected[name]) <= 1e-8
    assert abs(actual - full.Mass()) <= 1e-8


def test_scalar_rational_ellipse_and_placed_near_circle_preserve_author_mass(ellipse_prism):
    _, shape, expected, _ = ellipse_prism
    actual = topology.volume(shape)
    assert abs(actual - expected["volume_mm3"]) <= 1e-8
    assert abs(actual - topology.volume_properties(shape).Mass()) <= 1e-8


@pytest.mark.parametrize("kind", ["empty", "contact", "repeated", "nested", "mixed"])
def test_scalar_volume_keeps_empty_contact_and_repeated_tshape_boundary_semantics(kind):
    box = cq.Solid.makeBox(2, 3, 4)
    contact = box.intersect(box.translate((2, 0, 0)))
    shapes = {"empty": cq.Compound.makeCompound([]), "contact": contact,
              "repeated": cq.Compound.makeCompound([box, box]),
              "nested": cq.Compound.makeCompound([cq.Compound.makeCompound([box, box])]),
              "mixed": cq.Compound.makeCompound([box, box.Faces()[0]])}
    shape = shapes[kind]
    actual = topology.volume(shape)
    assert abs(actual - topology.volume_properties(shape).Mass()) <= 1e-10
    if kind in ("empty", "contact"):
        assert actual == 0
    if kind in ("repeated", "nested"):
        assert len(shape.Solids()) == 1
        assert abs(actual - 48) <= 1e-10


@pytest.mark.parametrize("fault", ["negative-error", "nan-error", "inf-error", "nan-mass", "inf-mass"])
def test_scalar_volume_rejects_its_native_error_and_mass_without_retry(monkeypatch, fault):
    error = -1. if fault == "negative-error" else math.nan if fault == "nan-error" else math.inf if fault == "inf-error" else 0.
    mass = math.nan if fault == "nan-mass" else math.inf if fault == "inf-mass" else 24.
    properties = SimpleNamespace(Mass=lambda: mass)
    monkeypatch.setattr(topology, "GProp_GProps", lambda: properties)
    calls = []
    def failed(*args):
        calls.append(args[2:])
        return error
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(VolumePropertiesGK_s=failed))
    with pytest.raises(topology.NativePropertiesError, match="native volume properties failed"):
        topology.volume(cq.Solid.makeBox(2, 3, 4))
    assert calls == [(1e-12, False, True, False, False, False)]


def test_scalar_volume_does_not_read_uncomputed_centroid_or_inertia(monkeypatch):
    def uncomputed():
        raise AssertionError("scalar volume read an uncomputed property")
    properties = SimpleNamespace(Mass=lambda: -24., CentreOfMass=uncomputed, MatrixOfInertia=uncomputed)
    monkeypatch.setattr(topology, "GProp_GProps", lambda: properties)
    calls = []
    def native(*args):
        calls.append(args[2:])
        return 0.
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(VolumePropertiesGK_s=native))
    assert topology.volume(cq.Solid.makeBox(2, 3, 4)) == -24.
    assert calls == [(1e-12, False, True, False, False, False)]


def test_scalar_native_exception_is_not_retried(monkeypatch):
    calls = []
    native_error = RuntimeError("native integration failed")
    def failed(*args):
        calls.append(args[2:])
        raise native_error
    monkeypatch.setattr(topology, "BRepGProp", SimpleNamespace(VolumePropertiesGK_s=failed))
    with pytest.raises(topology.NativePropertiesError, match="native volume properties failed") as failure:
        topology.volume(cq.Solid.makeBox(2, 3, 4))
    assert failure.value.__cause__ is native_error
    assert calls == [(1e-12, False, True, False, False, False)]
