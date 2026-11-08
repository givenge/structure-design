"""Formal transverse four-LINE Section sources, actual history and independent material."""
from copy import deepcopy
import hashlib
import math

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.TopTools import TopTools_ListOfShape
import pytest

from app import cad, sketch_section, topology
from test_sketch_line_section_sources import (
    CREATED, RECREATED, OPERATION, assert_sources, evidence, independent_target_plane,
    inspect_actual, native_case, resolve, rotate, write,
)


def oblique_case(path, *, slopes=(.1, .15), center=(10, 5), normal_sign=1, normal=None, height=8, distance=4, **options):
    case = native_case(path, height=height, distance=distance, **options)
    root_plane = case["independent_plane"]
    wanted = (cq.Vector(*normal) if normal is not None else
              root_plane.zDir - root_plane.xDir * slopes[0] - root_plane.yDir * slopes[1]).normalized()
    alignment = root_plane.zDir.dot(wanted)
    scalar = math.sqrt((1 + alignment) / 2)
    axis = root_plane.zDir.cross(wanted) / (2 * scalar)
    quaternion = (*axis.toTuple(), scalar)
    if normal_sign < 0:
        # Compose with a half-turn around the independent root x axis.
        left, right = cq.Vector(*quaternion[:3]), root_plane.xDir
        quaternion = (*(right * scalar + left.cross(right)).toTuple(), -left.dot(right))
    world_origin = root_plane.toWorldCoords(cq.Vector(*center, -distance if options.get("reverse") else distance))
    target = case["target"]
    translation = world_origin - rotate(target["origin"], quaternion)
    pose = {"translation_mm": list(translation.toTuple()), "rotation_xyzw": list(quaternion)}
    case["project"]["part_definitions"][0]["datums"][0]["pose"] = deepcopy(pose)
    case["context"]["datums"][("native", "section-plane")]["pose"] = deepcopy(pose)
    case["section_point"] = world_origin
    write(path / "oblique-input.json", {"project": case["project"], "source": case["source"],
          "operation_id": OPERATION, "slopes": list(slopes), "center": list(center), "normal_sign": normal_sign})
    return case


def assert_axial_topology(case, result):
    native = case["native"]
    faces = {key: topology.resolve(native, "face", key)[1] for key in case["source"]["source_face_keys"]}
    axials = {}
    for edge in native.Edges():
        sides = sorted(key for key, face in faces.items() if any(edge.isSame(member) for member in face.Edges()))
        if len(sides) == 2:
            descriptor = topology.describe(native, edge)
            assert descriptor["source_status"] == "unique" and len(descriptor["source_keys"]) == 1
            axials[descriptor["source_keys"][0]] = (edge, sides)
    assert len(axials) == 4
    assert {item["source"]["source_axial_edge_key"] for item in result["endpoints"]} == set(axials)
    records = {item["source_axial_edge_key"]: item for item in result["provenance"]["axial_parent_roles"]}
    assert set(records) == set(axials)
    for item in result["endpoints"]:
        source = item["source"]
        edge, sides = axials[source["source_axial_edge_key"]]
        curve = BRepAdaptor_Curve(edge.wrapped)
        assert curve.FirstParameter() + 1e-9 < item["axis_parameter"] < curve.LastParameter() - 1e-9
        incident = sorted(component["source"]["source_face_key"] for component in result["components"]
                          if source["endpoint_source_key"] in component["source"]["endpoint_source_keys"])
        assert incident == sides == records[source["source_axial_edge_key"]]["side_face_keys"]
        assert abs(records[source["source_axial_edge_key"]]["alignment"]) > 1e-12


def assert_oblique_material(case, result):
    root_plane, target_plane = case["independent_plane"], independent_target_plane(case)
    normal = target_plane.zDir
    denominator = normal.dot(root_plane.zDir)
    points = []
    for x, y in case["authored_points"]:
        base = root_plane.toWorldCoords(cq.Vector(x, y, 0))
        distance = (target_plane.origin - base).dot(normal) / denominator
        points.append(base + root_plane.zDir * distance)
    # Only authored corner/plane arithmetic creates the independent reference.
    expected_wire = cq.Wire.makePolygon(points, close=True)
    expected_face = cq.Face.makeFromWires(expected_wire)
    expected = cq.Shape.cast(BRepPrimAPI_MakePrism(expected_face.wrapped, normal.wrapped, True).Shape())
    actual_face = cq.Face.makeFromWires(result["wire"])
    actual = cq.Shape.cast(BRepPrimAPI_MakePrism(actual_face.wrapped, normal.wrapped, True).Shape())
    author = case["authored_points"]
    area = abs(math.fsum(a[0] * b[1] - a[1] * b[0] for a, b in zip(author, author[1:] + author[:1]))) / (2 * abs(denominator))
    assert all(min(math.dist(vertex.Center().toTuple(), point.toTuple()) for point in points) <= 1e-9
               for vertex in result["shape"].Vertices())
    path = case["path"]
    cq.exporters.export(case["native"], str(path / "native-root.step"))
    cq.exporters.export(result["shape"], str(path / "actual-section.step"))
    cq.exporters.export(expected, str(path / "independent-author-thin.step"))
    step_path = path / "actual-section-thin.step"
    cq.exporters.export(actual, str(step_path))
    material = []
    for label, shape in (("memory", actual), ("STEP", cq.importers.importStep(str(step_path)).val())):
        assert shape.isValid() and len(shape.Solids()) == 1 and BRepAlgoAPI_Check(shape.wrapped, False, True).IsValid()
        differences = [shape.cut(expected).Volume(), expected.cut(shape).Volume()]
        error = abs(shape.Volume() - area)
        assert max(differences) <= 1e-8 and error <= 1e-8
        material.append({"kind": label, "volume_mm3": shape.Volume(), "independent_volume_error_mm3": error,
                         "bidirectional_material_difference_mm3": differences})
    write(path / "actual-oblique-material.json", {"comparisons": material, "STEP_sha256": hashlib.sha256(step_path.read_bytes()).hexdigest(),
          "independent_author_intersection_points_mm": [point.toTuple() for point in points], "independent_area_mm2": area,
          "thin_length_mm": 1, "reference_kind": "independent authored corner/plane equation polygon"})


OBLIQUE_CASES = [
    ("single-tilt", {"slopes": (0, .1)}), ("opposite-tilt", {"slopes": (0, -.1)}),
    ("compound-center", {}), ("reverse-extrude", {"reverse": True}), ("anti-normal", {"normal_sign": -1}),
    ("XZ-root", {"plane": "XZ"}), ("YZ-root", {"plane": "YZ"}),
    ("concave", {"points": [[0, 0], [20, 0], [5, 4], [0, 10]]}),
    ("offset-origin", {"root_origin": (7, -4, 6), "target_origin": (3, -2, 1)}),
]


@pytest.mark.parametrize("name,options", OBLIQUE_CASES, ids=[item[0] for item in OBLIQUE_CASES])
def test_native_oblique_full_roles_same_history_shared_uv_and_independent_material(evidence, monkeypatch, name, options):
    case = oblique_case(evidence, **options)
    operations, original = [], sketch_section.BRepAlgoAPI_Section

    def capture(*args):
        operation = original(*args)
        operations.append(operation)
        return operation

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", capture)
    result = resolve(case)
    assert_sources(case, result, operations[-1])
    assert_axial_topology(case, result)
    assert_oblique_material(case, result)


def test_pose_parameters_and_author_order_keep_same_roles_while_creators_and_operation_do_not(evidence):
    variations = [{}, {"slopes": (.04, -.06), "distance": 5},
                  {"width": 26, "depth": 14, "height": 10, "distance": 5},
                  {"target_origin": (3, -2, 1), "order": (2, 0, 3, 1)}]
    signatures = []
    for i, options in enumerate(variations):
        case = oblique_case(evidence / str(i), **options)
        result = resolve(case)
        assert_axial_topology(case, result)
        signatures.append(([item["source"] for item in result["components"]], [item["source"] for item in result["endpoints"]]))
    assert all(item == signatures[0] for item in signatures)
    for field in ("feature_created", "profile_created", "target_created"):
        changed = resolve(oblique_case(evidence / field, **{field: RECREATED}))
        signature = ([item["source"] for item in changed["components"]], [item["source"] for item in changed["endpoints"]])
        assert {item["component_source_key"] for item in signature[0]}.isdisjoint(item["component_source_key"] for item in signatures[0][0])
        assert {item["endpoint_source_key"] for item in signature[1]}.isdisjoint(item["endpoint_source_key"] for item in signatures[0][1])
    changed = resolve(case, operation_id="another-operation")
    assert {item["source"]["component_source_key"] for item in changed["components"]}.isdisjoint(item["component_source_key"] for item in signatures[0][0])
    assert {item["source"]["endpoint_source_key"] for item in changed["endpoints"]}.isdisjoint(item["endpoint_source_key"] for item in signatures[0][1])
    write(evidence / "stable-oblique-role-identities.json", {"same_source_signatures": signatures})


REJECTED_PLANES = [
    ("vertical", {"normal": (1, 0, 0)}), ("cap-clipped", {"slopes": (.3, 0), "center": (0, 0), "distance": -1}),
    ("side-common", {"normal": (1, 0, 0), "center": (0, 5)}),
    ("start-cap", {"slopes": (0, 0), "distance": 0}), ("end-cap", {"slopes": (0, 0), "distance": 8}),
    ("start-vertex-touch", {"center": (0, 0), "distance": 0}),
    ("start-rim-inside", {"center": (0, 0), "distance": 5e-10}),
    ("start-rim-outside", {"center": (0, 0), "distance": -5e-10}),
    ("end-vertex-touch", {"center": (20, 10), "distance": 8}),
    ("end-rim-inside", {"center": (20, 10), "distance": 8-5e-10}),
    ("end-rim-outside", {"center": (20, 10), "distance": 8+5e-10}),
    ("outside", {"slopes": (0, 0), "distance": 9}),
    ("near-axial-parallel", {"normal": (1, 0, 1e-13)}),
]


@pytest.mark.parametrize("name,options", REJECTED_PLANES, ids=[item[0] for item in REJECTED_PLANES])
def test_valid_four_edge_cap_vertical_rim_or_nontransverse_results_gain_no_section_roles(evidence, name, options):
    case = oblique_case(evidence, **options)
    _, actual = inspect_actual(case)
    if name in ("vertical", "cap-clipped", "start-cap", "end-cap"):
        assert actual.isValid() and len(actual.Edges()) == len(actual.Vertices()) == 4
    with pytest.raises(cad.GeometryFailure, match="unsupported_section_plane|ambiguous_section_endpoint|invalid_section_curve") as rejected:
        resolve(case)
    write(evidence / "oblique-rejection.json", {"case": name, "error": str(rejected.value),
          "actual_edge_count": len(actual.Edges()), "actual_vertex_count": len(actual.Vertices())})


def test_real_oblique_solver_weld_geometry_still_has_ambiguous_axial_authors(evidence):
    case = oblique_case(evidence, solver_weld=True)
    operation, actual = inspect_actual(case)
    assert actual.isValid() and len(actual.Edges()) == len(actual.Vertices()) == 4
    parents = [edge for edge in case["native"].Edges() if any(
        any(cq.Shape.cast(descendant).isSame(vertex) for vertex in actual.Vertices())
        for descendant in topology._history_shapes(operation.Generated(edge.wrapped)))]
    assert len(parents) == 4
    descriptors = [topology.describe(case["native"], item) for item in parents]
    assert all(item["source_status"] == "ambiguous" for item in descriptors)
    with pytest.raises(cad.GeometryFailure, match="ambiguous_section_endpoint") as rejected:
        resolve(case)
    write(evidence / "oblique-real-weld-rejection.json", {"gap_mm": 5e-7, "actual_axial_parent_sources": descriptors, "error": str(rejected.value)})


@pytest.mark.parametrize("fault", ["missing-side-generated", "false-ancestor", "untracked-vertex-contributor", "cap-edge-as-axial", "copied-wire"])
def test_oblique_authority_requires_actual_full_history_and_retained_members(evidence, monkeypatch, fault):
    case = oblique_case(evidence)
    native = topology.copy(case["native"])
    _, side = topology.resolve(native, "face", case["source"]["source_face_keys"][0])
    axis_key = topology.source_key("prism", "root", "root-profile", [CREATED, CREATED], "vertex", ["side0", "side3"])
    _, axis = topology.resolve(native, "edge", axis_key)
    cap_key = topology.source_key("prism", "root", "root-profile", [CREATED, CREATED], "entity", "side0", "start")
    _, cap_edge = topology.resolve(native, "edge", cap_key)
    spare = native.Vertices()[0]
    sources = dict(topology.entries(native))
    sources.pop(spare, None)
    topology.attach(native, sources)
    original, observed = sketch_section.BRepAlgoAPI_Section, {}

    class FaultedHistory:
        def __init__(self, *args):
            self.builder = original(*args)

        def __getattr__(self, name):
            return getattr(self.builder, name)

        def Generated(self, parent):
            if fault == "missing-side-generated" and parent.IsSame(side.wrapped):
                observed["mutation"] = "removed real Generated side"
                return TopTools_ListOfShape()
            if fault == "cap-edge-as-axial" and parent.IsSame(axis.wrapped):
                observed["mutation"] = "moved real generated Vertex to cap-rim parent"
                return TopTools_ListOfShape()
            if ((fault == "cap-edge-as-axial" and parent.IsSame(cap_edge.wrapped))
                    or (fault == "untracked-vertex-contributor" and parent.IsSame(spare.wrapped))):
                rows = TopTools_ListOfShape()
                for item in topology._history_shapes(self.builder.Generated(parent)):
                    rows.Append(item)
                descendants = list(topology._history_shapes(self.builder.Generated(axis.wrapped)))
                assert len(descendants) == 1
                rows.Append(descendants[0])
                observed["mutation"] = "added real Section Vertex to cap/untracked parent"
                return rows
            return self.builder.Generated(parent)

        def HasAncestorFaceOn1(self, edge, face):
            if fault == "false-ancestor":
                observed["mutation"] = "denied actual root ancestor"
                return False
            return self.builder.HasAncestorFaceOn1(edge, face)

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", FaultedHistory)
    if fault == "copied-wire":
        assemble = cq.Wire.assembleEdges

        def copied(edges):
            observed["mutation"] = "replaced actual wire members with coordinate copies"
            return assemble([cq.Edge.makeLine(edge.startPoint(), edge.endPoint()) for edge in edges])

        monkeypatch.setattr(cq.Wire, "assembleEdges", copied)
    with pytest.raises(cad.GeometryFailure, match="ambiguous_section_(endpoint|provenance)|invalid_section_curve") as rejected:
        resolve(case, native=native)
    assert observed["mutation"]
    write(evidence / "oblique-fault-rejection.json", {"fault": fault, "mutation": observed["mutation"], "error": str(rejected.value)})
