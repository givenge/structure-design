import hashlib
import io
import itertools
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import cadquery as cq
import numpy as np
import pytest
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape, BRepOffsetAPI_ThruSections
from OCP.GeomAbs import GeomAbs_Intersection
from OCP.gp import gp_Pnt
from scipy.spatial import ConvexHull

from app import topology


def brep_bytes(shape):
    buffer = io.BytesIO()
    assert shape.exportBrep(buffer)
    return buffer.getvalue()


def pyramid_offset():
    corners = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)]
    apex = cq.Vertex(BRepBuilderAPI_MakeVertex(gp_Pnt(2, 3, 10)).Vertex())
    loft = BRepOffsetAPI_ThruSections(True, True)
    loft.AddWire(cq.Wire.makePolygon([cq.Vector(*point) for point in corners], close=True).wrapped)
    loft.AddVertex(apex.wrapped)
    loft.Build()
    original = cq.Shape.cast(loft.Shape())
    assert original.isValid() and apex in original.Vertices()
    source = topology.source_key("vertex-split", "pyramid", "apex")
    topology.attach(original, {apex: ({source}, False)})
    opening = brep_bytes(original)
    operation = BRepOffsetAPI_MakeOffsetShape()
    operation.PerformByJoin(original.wrapped, 0.5, 1e-7, Intersection=True, Join=GeomAbs_Intersection)
    assert operation.IsDone()
    output = cq.Shape.cast(operation.Shape())
    assert output.isValid() and len(output.Solids()) == 1
    assert brep_bytes(original) == opening
    return original, apex, source, operation, output, corners


def actual_apex_fan(original, apex, operation, output):
    side_faces = [face for face in original.Faces() if apex in face.Vertices()]
    assert len(side_faces) == 4
    generated_faces = {cq.Shape.cast(item) for face in side_faces for item in operation.Generated(face.wrapped)}
    assert len(generated_faces) == 4 and generated_faces <= set(output.Faces())
    return {vertex for vertex in output.Vertices()
            if sum(vertex in face.Vertices() for face in generated_faces) == 3}


def independent_offset_volume(corners, apex, offset):
    planes = [(np.array((0.0, 0.0, -1.0)), offset)]
    inside = np.array((5.0, 5.0, 1.0))
    for first, second in zip(corners, corners[1:] + corners[:1]):
        a, b = np.array(first), np.array(second)
        normal = np.cross(b - a, np.array(apex) - a)
        normal = normal / np.linalg.norm(normal)
        if np.dot(normal, inside - a) > 0:
            normal = -normal
        planes.append((normal, np.dot(normal, a) + offset))
    points = []
    for triple in itertools.combinations(planes, 3):
        matrix = np.array([row[0] for row in triple])
        if abs(np.linalg.det(matrix)) < 1e-12:
            continue
        point = np.linalg.solve(matrix, [row[1] for row in triple])
        if all(np.dot(normal, point) <= distance + 1e-9 for normal, distance in planes):
            points.append(point)
    assert len(points) == 6
    return ConvexHull(points).volume


def test_actual_offset_apex_fan_exposes_incomplete_direct_vertex_history(tmp_path):
    original, apex, _, operation, output, corners = pyramid_offset()
    fan = actual_apex_fan(original, apex, operation, output)
    assert len(fan) == 2
    first, second = fan
    assert not first.isSame(second)
    assert (first.Center() - second.Center()).Length > 0.01
    direct = {cq.Shape.cast(item) for item in operation.Generated(apex.wrapped)}
    assert len(direct) == 1 and direct < fan
    assert not len(operation.Modified(apex.wrapped))
    expected = independent_offset_volume(corners, apex.Center().toTuple(), 0.5)
    assert topology.volume(output) == pytest.approx(expected, abs=1e-8, rel=0)
    path = tmp_path / "pyramid-offset.step"
    cq.exporters.export(output, str(path))
    saved = hashlib.sha256(path.read_bytes()).hexdigest()
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1 and len(restored.Vertices()) == 6
    assert topology.volume(restored) == pytest.approx(expected, abs=1e-8, rel=0)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == saved


def test_high_valence_generated_vertex_does_not_claim_unique_source():
    original, apex, source, operation, output, _ = pyramid_offset()
    changed = topology.history(output, [original], operation, "offset")
    key = topology.source_key("generated", "offset", "Vertex", [source])
    direct = cq.Shape.cast(next(iter(operation.Generated(apex.wrapped))))
    assert topology.describe(changed, direct) == {"source_keys": [key], "source_status": "ambiguous"}
    assert topology.resolve(changed, "vertex", key) == ("ambiguous", None)
    assert topology.resolve(changed, "vertex", source) == ("missing", None)
    assert topology.resolve(original, "vertex", source) == ("unique", apex)


def test_three_face_generated_vertex_keeps_its_unique_native_source():
    original = topology.box(10, 10, 10, ["offset-box", "created"])
    operation = BRepOffsetAPI_MakeOffsetShape()
    operation.PerformByJoin(original.wrapped, 0.5, 1e-7, Intersection=True, Join=GeomAbs_Intersection)
    assert operation.IsDone()
    output = topology.history(cq.Shape.cast(operation.Shape()), [original], operation, "offset")
    assert output.isValid()
    for apex in original.Vertices():
        source = topology.describe(original, apex)["source_keys"]
        assert len(source) == 1
        key = topology.source_key("generated", "offset", "Vertex", source)
        direct = cq.Shape.cast(next(iter(operation.Generated(apex.wrapped))))
        assert topology.resolve(output, "vertex", key) == ("unique", direct)


@pytest.mark.parametrize("kind", ["copy", "transform", "clean"])
def test_high_valence_original_vertex_keeps_real_unchanged_or_modified_source(kind):
    original, apex, source, _, _, _ = pyramid_offset()
    opening = brep_bytes(original)
    if kind == "copy":
        changed = topology.copy(original)
    elif kind == "transform":
        changed = topology.rotated(original, cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 90)
    else:
        changed = topology.clean(original)
    state, actual = topology.resolve(changed, "vertex", source)
    assert changed.isValid() and state == "unique" and actual in changed.Vertices()
    expected = (-3, 2, 10) if kind == "transform" else apex.Center().toTuple()
    assert actual.Center().toTuple() == pytest.approx(expected, abs=1e-9, rel=0)
    assert brep_bytes(original) == opening


@pytest.mark.parametrize("builder", ["api", "native"])
def test_compiled_native_split_history_keeps_both_actual_descendants_and_step(tmp_path, builder):
    assert topology._native_offset_history is not None, "run make native-topology-history before backend tests"
    original, apex, source, operation, output, corners = pyramid_offset()
    original_bytes, output_bytes = brep_bytes(original), brep_bytes(output)
    offset = operation.MakeOffset()
    direct = {cq.Shape.cast(item) for item in topology._native_offset_history.generated(offset, apex.wrapped)}
    assert len(direct) == 2 and direct <= set(output.Vertices())
    assert direct == actual_apex_fan(original, apex, operation, output)
    assert len(operation.Generated(apex.wrapped)) == 1
    changed = topology.history(output, [original], operation if builder == "api" else offset, "offset")
    key = topology.source_key("generated", "offset", "Vertex", [source])
    for vertex in direct:
        assert topology.describe(changed, vertex) == {"source_keys": [key], "source_status": "ambiguous"}
    assert topology.resolve(changed, "vertex", key) == ("ambiguous", None)
    assert topology.resolve(changed, "vertex", source) == ("missing", None)
    assert topology.resolve(original, "vertex", source) == ("unique", apex)
    copied = topology.copy(changed)
    assert len([vertex for vertex in copied.Vertices() if key in topology.describe(copied, vertex)["source_keys"]]) == 2
    assert topology.resolve(copied, "vertex", key) == ("ambiguous", None)
    assert brep_bytes(original) == original_bytes and brep_bytes(changed) == output_bytes
    expected = independent_offset_volume(corners, apex.Center().toTuple(), 0.5)
    assert topology.volume(changed) == pytest.approx(expected, abs=1e-8, rel=0)
    path = tmp_path / "native-split.step"
    cq.exporters.export(changed, str(path))
    saved_bytes = path.read_bytes()
    restored = cq.importers.importStep(str(path)).val()
    assert restored.isValid() and len(restored.Solids()) == 1 and len(restored.Vertices()) == 6
    assert topology.volume(restored) == pytest.approx(expected, abs=1e-8, rel=0)
    assert path.read_bytes() == saved_bytes


def test_missing_native_module_keeps_incomplete_high_valence_history_ambiguous(monkeypatch):
    monkeypatch.setattr(topology, "_native_offset_history", None)
    original, apex, source, operation, output, _ = pyramid_offset()
    direct = cq.Shape.cast(next(iter(operation.Generated(apex.wrapped))))
    changed = topology.history(output, [original], operation, "offset")
    key = topology.source_key("generated", "offset", "Vertex", [source])
    assert topology.describe(changed, direct) == {"source_keys": [key], "source_status": "ambiguous"}
    assert topology.resolve(changed, "vertex", key) == ("ambiguous", None)
    assert len([vertex for vertex in changed.Vertices() if key in topology.describe(changed, vertex)["source_keys"]]) == 1


@pytest.mark.parametrize("previous_join", [False, True])
def test_simple_offset_does_not_use_an_unbuilt_or_stale_join_history(monkeypatch, previous_join):
    original = topology.box(10, 10, 10, ["simple-offset-box", "created"])
    operation = BRepOffsetAPI_MakeOffsetShape()
    if previous_join:
        operation.PerformByJoin(original.wrapped, 0.5, 1e-7, Intersection=True, Join=GeomAbs_Intersection)
        assert operation.IsDone()
    operation.PerformBySimple(original.wrapped, 1)
    assert operation.IsDone()
    output = cq.Shape.cast(operation.Shape())
    assert output.isValid()
    native = operation.MakeOffset()
    assert not native.IsDone() or not native.Shape().IsSame(output.wrapped)

    def unexpected_generated(*args):
        raise AssertionError("Simple offset used a different Join result's history")

    monkeypatch.setattr(topology, "_native_offset_history", SimpleNamespace(generated=unexpected_generated))
    changed = topology.history(output, [original], operation, "offset")
    changed_sources = dict(topology.entries(changed))
    monkeypatch.setattr(topology, "_native_offset_history", None)
    expected = topology.history(output, [original], operation, "offset")
    assert changed_sources == topology.entries(expected)


@pytest.mark.parametrize("protocol,version", [(2, "7.9.3"), (1, "7.9.2")])
def test_native_history_protocol_or_kernel_mismatch_is_rejected(protocol, version):
    script = """
import sys
from types import SimpleNamespace
sys.modules['app._native_topology_history'] = SimpleNamespace(protocol_version=int(sys.argv[1]), occt_version=sys.argv[2])
try:
    import app.topology
except RuntimeError as exc:
    assert 'native topology history version mismatch' in str(exc)
else:
    raise AssertionError('incompatible native history module was accepted')
"""
    result = subprocess.run([sys.executable, "-c", script, str(protocol), version],
                            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
