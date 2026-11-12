"""Signature ties cannot move actual points or grant a duplicate source."""

import copy
import math
from hashlib import sha256

import cadquery as cq
import pytest

from app import cad, topology


@pytest.mark.parametrize("sign", [1, -1])
def test_signature_half_ties_preserve_six_decimals_and_distinct_support(sign):
    first, second = sign * 7.0000005000000005, sign * 7.0000005
    assert abs(first - second) == math.ulp(first)
    assert cad._topology_coordinates([first]) != cad._topology_coordinates([second])
    assert cad._topology_signature_coordinates([first]) == cad._topology_signature_coordinates([second]) == [sign * 7.0]
    assert cad._topology_signature_coordinates([sign * (7.0000005 - 1e-9)]) != cad._topology_signature_coordinates([sign * (7.0000005 + 1e-9)])
    values = [0., -0., 5e-8, -5e-8, 7.123456, 7.123457, 2e9, 3e9, 1e300, float("inf"), float("-inf")]
    original = list(values)
    assert cad._topology_signature_coordinates(values) == cad._topology_coordinates(values)
    assert values == original


def test_signature_half_tie_keeps_real_vertex_datum_baseline_and_pose():
    shape = topology.translated(topology.box(1, 1, 1, ["half-tie-box"]),
                                (7.0000005000000005, -4, 15))
    vertex = next(point for point in shape.Vertices()
                  if point.Center().toTuple() == (7.0000005000000005, -4, 15))
    identity = topology.describe(shape, vertex)
    assert identity["source_status"] == "unique" and len(identity["source_keys"]) == 1
    actual_point = [7.000001, -4, 15]
    assert cad._topology_point(vertex.Center()) == actual_point
    assert cad._topology_signature_coordinates(vertex.Center().toTuple()) == [7., -4, 15]
    assert cad._vertex_topology_signature(vertex)[1]["point_mm"] == actual_point
    pose = {"translation_mm": [12, 8, 16], "rotation_xyzw": [0, 0, 0, 1]}
    datum = {"datum_id": "point", "kind": "point", "pose": copy.deepcopy(pose),
             "topology_source": {"kind": "vertex", "part_id": "box", "source_key": identity["source_keys"][0],
                                 "source_point_mm": list(actual_point)}}
    context = {"instances": [{"instance_id": "box", "definition_id": "box"}], "definitions": {"box": {}}}
    before = copy.deepcopy(datum)
    recovered = cad._recover_datum(shape, "box", datum, {}, context)
    assert recovered["status"] == "unique" and recovered["source_point_mm"] == actual_point
    assert recovered["pose"] == pose and datum["pose"] == pose
    assert datum["topology_source"] == before["topology_source"]


def test_length_signature_half_ties_keep_six_decimals_and_distinct_lengths():
    lengths = [7.9999995, math.nextafter(7.9999995, 0.), 9.9999995]
    for length in lengths:
        edge = cq.Edge.makeLine((0, 0, 0), (length, 0, 0))
        assert edge.Length() == length
        assert cad._edge_topology_signature(edge)[1]["length_mm"] == cad._topology_signature_coordinates([length])[0]
    below = cq.Edge.makeLine((0, 0, 0), (7.9999995 - 1e-9, 0, 0))
    above = cq.Edge.makeLine((0, 0, 0), (7.9999995 + 1e-9, 0, 0))
    assert cad._edge_topology_signature(below)[1]["length_mm"] != cad._edge_topology_signature(above)[1]["length_mm"]


def test_real_half_tie_duplicate_edges_stay_unselectable():
    first = cq.Edge.makeLine((7.0000005000000005, 0, 0), (7.0000005000000005, 0, 2))
    second = cq.Edge.makeLine((7.0000005, 0, 0), (7.0000005, 0, 2))
    assert cad._edge_topology_signature(first) == cad._edge_topology_signature(second)
    box = cq.Solid.makeBox(1, 1, 1)
    compound = cq.Compound.makeCompound([box, first, second])
    _, references = cad._topology_preview(compound, "half-tie", 1)
    fingerprint = sha256(cad._edge_topology_signature(first)[0].encode()).hexdigest()
    matches = [reference for reference in references if reference["kind"] == "edge" and reference["fingerprint"] == fingerprint]
    assert len(matches) == 1 and matches[0]["selectable"] is False
    assert matches[0]["source_status"] == "untracked" and matches[0]["source_keys"] == []
