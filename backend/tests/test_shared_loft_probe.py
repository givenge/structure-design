"""Isolated candidate checks; these do not enable shared loft in the product."""

import cadquery as cq
import pytest

from app import topology
from test_coincident_sketch_topology import CONSUMED, SURVIVING, shared_arc_sketch, solved


BASE_PROFILE_WIRE = topology._profile_wire
BASE_SOURCE_KEY = topology.source_key


def sections(count=2, height=8, growth=0):
    radii = (5, 6) if count == 2 else (5, 7, 6)
    data = [solved(shared_arc_sketch(radius=radius + growth)) for radius in radii]
    locations = [cq.Location(cq.Vector(0, 0, index * height / (count - 1))) for index in range(count)]
    ids = [f"section{index}" for index in range(count)]
    return data, locations, ids


def fixed_loft(monkeypatch, count=2, ruled=True, height=8, growth=0, generation=None):
    data, locations, ids = sections(count, height, growth)
    origins = {}

    def source_key(*origin):
        key = BASE_SOURCE_KEY(*origin)
        origins[key] = origin
        return key

    def fixed_profile(entity_edges, location):
        monkeypatch.setattr(topology, "_profile_wire", BASE_PROFILE_WIRE)
        try:
            face, actual = topology._profile_face(entity_edges, location)
        finally:
            monkeypatch.setattr(topology, "_profile_wire", fixed_profile)
        assert set(actual) == set(SURVIVING)
        return face.outerWire(), actual

    monkeypatch.setattr(topology, "source_key", source_key)
    monkeypatch.setattr(topology, "_profile_wire", fixed_profile)
    shape = topology.loft([item[4] for item in data], locations, "shared", ids, ruled, generation)
    expected = cq.Solid.makeLoft([item[1][0].moved(location) for item, location in zip(data, locations)], ruled)
    return shape, expected, ids, origins


def restored_step(shape, path):
    cq.exporters.export(shape, str(path))
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1
    assert restored.Volume() == pytest.approx(shape.Volume(), rel=1e-7)
    return restored


def assert_real_sources(shape, ids, origins, ruled):
    assert shape.isValid() and len(shape.Solids()) == 1
    assert len(shape.Faces()) == 2 + 4 * (len(ids) - 1 if ruled else 1)
    assert all(topology.describe(shape, face)["source_status"] == "unique" for face in shape.Faces())
    for role, section in (("start", ids[0]), ("end", ids[-1])):
        assert topology.resolve(shape, "face", BASE_SOURCE_KEY("loft", "shared", section, "cap", role))[0] == "unique"
    for section in (ids[0], ids[-1]):
        for entity in SURVIVING:
            assert topology.resolve(shape, "edge", BASE_SOURCE_KEY("loft", "shared", section,
                                     "section", section, "entity", entity, "boundary"))[0] == "unique"
        for entity in CONSUMED:
            assert topology.resolve(shape, "edge", BASE_SOURCE_KEY("loft", "shared", section,
                                     "section", section, "entity", entity, "boundary"))[0] == "missing"
    real_origins = [origins[key] for sources, _ in topology.entries(shape).values() for key in sources]
    assert not any(entity in repr(origin) for origin in real_origins for entity in CONSUMED)
    side_origins = [origins[topology.describe(shape, face)["source_keys"][0]] for face in shape.Faces()
                    if origins[topology.describe(shape, face)["source_keys"][0]][3] in ("segment", "generated")]
    for entity in SURVIVING:
        assert any(entity in repr(origin) for origin in side_origins)
    if ruled:
        for index in range(len(ids) - 1):
            for entity in SURVIVING:
                assert any(origin[3] == "segment" and origin[4] == [ids[index], ids[index + 1], entity]
                           for origin in side_origins)


@pytest.mark.parametrize("ruled,count", [(False, 2), (True, 2), (True, 3)])
def test_fixed_shared_loft_matches_actual_legacy_step_with_real_sources(monkeypatch, tmp_path, ruled, count):
    shape, expected, ids, origins = fixed_loft(monkeypatch, count=count, ruled=ruled)
    assert_real_sources(shape, ids, origins, ruled)
    baseline = restored_step(expected, tmp_path / "legacy.step")
    assert shape.Volume() == pytest.approx(baseline.Volume(), rel=1e-7)
    assert shape.cut(baseline).Volume() < 1e-6
    assert baseline.cut(shape).Volume() < 1e-6
    actual = restored_step(shape, tmp_path / "candidate.step")
    assert actual.cut(baseline).Volume() < 1e-6
    assert baseline.cut(actual).Volume() < 1e-6


@pytest.mark.parametrize("ruled,count", [(False, 2), (True, 3)])
def test_fixed_shared_loft_dimensions_keep_source_identity_and_real_step(monkeypatch, tmp_path, ruled, count):
    original, _, _, _ = fixed_loft(monkeypatch, count=count, ruled=ruled)
    resized, expected, ids, origins = fixed_loft(monkeypatch, count=count, ruled=ruled, height=13, growth=1)
    assert_real_sources(resized, ids, origins, ruled)
    old_keys = {key for keys, _ in topology.entries(original).values() for key in keys}
    new_keys = {key for keys, _ in topology.entries(resized).values() for key in keys}
    assert old_keys == new_keys
    baseline = restored_step(expected, tmp_path / "resized-legacy.step")
    assert resized.Volume() == pytest.approx(baseline.Volume(), rel=1e-7)
    assert resized.cut(baseline).Volume() < 1e-6
    assert baseline.cut(resized).Volume() < 1e-6
    _, cap = topology.resolve(resized, "face", BASE_SOURCE_KEY("loft", "shared", ids[-1], "cap", "end"))
    assert cap.Center().z == pytest.approx(13)


def test_fixed_shared_three_section_smooth_loft_changes_actual_material_region(monkeypatch, tmp_path):
    shape, expected, _, _ = fixed_loft(monkeypatch, count=3, ruled=False)
    assert shape.isValid() and len(shape.Solids()) == 1
    baseline = restored_step(expected, tmp_path / "smooth-legacy.step")
    assert abs(shape.Volume() - baseline.Volume()) > 1e-4
    assert shape.cut(baseline).Volume() > 0.1
    assert baseline.cut(shape).Volume() > 0.1


def test_raw_shared_author_wires_do_not_make_a_valid_loft():
    data, locations, ids = sections()
    shape = topology.loft([item[4] for item in data], locations, "shared", ids, True)
    expected = cq.Solid.makeLoft([item[1][0].moved(location) for item, location in zip(data, locations)], True)
    assert expected.isValid() and len(expected.Solids()) == 1
    assert not shape.isValid()
