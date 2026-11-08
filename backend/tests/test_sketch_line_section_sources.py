"""Internal four-LINE Section: actual provenance, shared members and real material.

No public group relation or serialized solver authority is introduced by this stage.
"""
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re

import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check, BRepAlgoAPI_Section
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.TopTools import TopTools_ListOfShape
from OCP.TopoDS import TopoDS_Face
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
import pytest

from app import cad, sketch_section, topology
from app.domain import Datum, Feature, PartDefinition, PartInstance, Project, Sketch
from app.sketch_section import resolve_line_section_loop


CREATED = "2026-11-07T08:00:00+00:00"
RECREATED = "2026-11-07T09:00:00+00:00"
OPERATION = "native-four-line-operation"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


@pytest.fixture
def evidence(tmp_path, request):
    if directory := os.environ.get("LINE_SECTION_EVIDENCE"):
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", request.node.name)
        path = Path(directory) / (name + "-" + hashlib.sha256(request.node.nodeid.encode()).hexdigest()[:8])
        path.mkdir(parents=True, exist_ok=True)
        return path
    return tmp_path


def rotate(vector, quaternion):
    # Independent quaternion-vector formula, separate from the CAD frame helper.
    value, axis, scalar = cq.Vector(*vector), cq.Vector(*quaternion[:3]), quaternion[3]
    return value + axis.cross(value) * (2 * scalar) + axis.cross(axis.cross(value)) * 2


def source_for(project):
    feature, profile = project["features"][0], project["sketches"][0]
    return {"definition_id": "native", "source_feature_id": "root", "source_feature_created_at": feature["created_at"],
            "source_face_keys": sorted(topology.source_key("prism", "root", "root-profile",
                [feature["created_at"], profile["created_at"]], "entity", item["entity_id"], "side") for item in profile["entities"])}


def native_case(path, *, width=20, depth=10, height=4, distance=2, reverse=False, plane="XY", order=(0, 1, 2, 3),
                anti=False, root_origin=(0, 0, 0), points=None,
                target_plane=None, target_rotation=None, target_origin=(0, 0, 0), solver_weld=False,
                feature_created=CREATED, profile_created=CREATED, target_created=CREATED):
    path.mkdir(parents=True, exist_ok=True)
    points = points or [[0, 0], [width, 0], [width, depth], [0, depth]]
    entities = [{"entity_id": "side" + str(index), "type": "line", "start": points[index], "end": points[(index + 1) % 4]}
                for index in range(4)]
    if solver_weld:
        entities[1]["start"] = [width + 5e-7, 0]
    axes = {"XY": ((1, 0, 0), (0, 0, 1)), "XZ": ((1, 0, 0), (0, -1, 0)), "YZ": ((0, 1, 0), (1, 0, 0))}
    root_x, root_normal = (cq.Vector(*axis) for axis in axes[plane])
    root_point = cq.Vector(*root_origin)
    independent_plane = cq.Plane(origin=root_point, xDir=root_x, normal=root_normal)
    section_point = root_point + root_normal * (distance * (-1 if reverse else 1))
    target_plane = target_plane or plane
    rotation = target_rotation or ((1, 0, 0, 0) if anti else (0, 0, 0, 1))
    target_position = section_point - rotate(target_origin, rotation)
    datum = Datum(datum_id="section-plane", name="截面", kind="plane", pose={
        "translation_mm": list(target_position.toTuple()), "rotation_xyzw": list(rotation)})
    profile = Sketch(sketch_id="root-profile", name="四线根", plane=plane, origin=list(root_origin),
                     created_at=profile_created, modified_at=profile_created,
                     entities=[entities[index] for index in order],
                     constraints=[{"constraint_id": "fixed-" + item["entity_id"], "kind": "fixed", "entity_ids": [item["entity_id"]]}
                                  for item in entities])
    target = Sketch(sketch_id="section-profile", name="截面轮廓", plane=target_plane, origin=list(target_origin),
                    datum_definition_id="native", datum_id="section-plane", created_at=target_created, modified_at=target_created,
                    entities=[{"entity_id": "target-probe", "type": "circle", "center": [0, 0], "radius": 1}],
                    constraints=[{"constraint_id": "fixed-target-probe", "kind": "fixed", "entity_ids": ["target-probe"]}])
    feature = Feature(feature_id="root", name="四线拉伸", type="extrude", created_at=feature_created, modified_at=feature_created,
                      parameters={"sketch_id": "root-profile", "length": height, "reverse": reverse})
    definition = PartDefinition(definition_id="native", name="原生零件", kind="manufactured", source_part_id="root",
                                source_feature_ids=["root"], datums=[datum])
    project = Project(name="四线内部来源验收", template_id="blank", sketches=[profile, target], features=[feature],
                      part_definitions=[definition], instances=[PartInstance(instance_id="root", definition_id="native", name="根实例")]).model_dump()
    context = {}
    result = cad.build_geometry(project, path / "root", projection_context=context)
    assert result["status"] == "success", result["diagnostics"]
    native = context["shapes"]["root"]
    source = source_for(project)
    write(path / "native-input.json", {"project": project, "source": source, "operation_id": OPERATION})
    return {"project": project, "target": project["sketches"][1], "context": context, "native": native, "source": source,
            "independent_plane": independent_plane, "section_point": section_point, "sizes": (width, depth, height),
            "authored_points": points, "path": path}


def resolve(case, **overrides):
    return resolve_line_section_loop(overrides.get("project", case["project"]), overrides.get("target", case["target"]),
        overrides.get("source", case["source"]), overrides.get("native", case["native"]),
        overrides.get("datums", case["context"]["datums"]), case["context"]["step_sources"],
        operation_id=overrides.get("operation_id", OPERATION))


def independent_target_plane(case):
    target = case["target"]
    datum = case["context"]["datums"][(target["datum_definition_id"], target["datum_id"])]
    axes = {"XY": ((1, 0, 0), (0, 0, 1)), "XZ": ((1, 0, 0), (0, -1, 0)), "YZ": ((0, 1, 0), (1, 0, 0))}
    origin = cq.Vector(*datum["pose"]["translation_mm"]) + rotate(target["origin"], datum["pose"]["rotation_xyzw"])
    x, normal = (rotate(axis, datum["pose"]["rotation_xyzw"]) for axis in axes[target["plane"]])
    return cq.Plane(origin=origin, xDir=x, normal=normal)


def inspect_actual(case, native=None):
    native = native if native is not None else case["native"]
    plane = independent_target_plane(case)
    origin, normal = plane.origin, plane.zDir
    builder = BRepAlgoAPI_Section(native.wrapped, gp_Pln(gp_Pnt(*origin.toTuple()), gp_Dir(*normal.toTuple())), False)
    builder.Build()
    assert builder.IsDone()
    shape = cq.Shape.cast(builder.Shape())
    write(case["path"] / "independent-actual-builder.json", {"is_done": True, "edge_count": len(shape.Edges()),
          "vertex_count": len(shape.Vertices()), "face_count": len(shape.Faces()), "solid_count": len(shape.Solids()),
          "edges_same_as_root": [any(edge.isSame(parent) for parent in native.Edges()) for edge in shape.Edges()]})
    return builder, shape


def assert_sources(case, result, operation=None):
    native, shape, wire = case["native"], result["shape"], result["wire"]
    assert shape.isValid() and len(shape.Edges()) == len(shape.Vertices()) == 4
    assert not shape.Faces() and not shape.Solids()
    assert wire.isValid() and wire.IsClosed() and len(wire.Edges()) == len(wire.Vertices()) == 4
    assert all(any(edge.isSame(member) for member in shape.Edges()) for edge in wire.Edges())
    assert all(any(vertex.isSame(member) for member in shape.Vertices()) for vertex in wire.Vertices())
    assert all(not edge.isSame(parent) for edge in shape.Edges() for parent in native.Edges())
    assert all(not vertex.isSame(parent) for vertex in shape.Vertices() for parent in native.Vertices())
    components, endpoints = result["components"], result["endpoints"]
    sources = [item["source"] for item in components]
    assert [item["source_face_key"] for item in sources] == sorted(case["source"]["source_face_keys"])
    endpoint_keys = [item["source"]["endpoint_source_key"] for item in endpoints]
    assert len(set(endpoint_keys)) == 4 and endpoint_keys == sorted(endpoint_keys)
    assert len({item["source"]["source_axial_edge_key"] for item in endpoints}) == 4
    assert len({item["component_source_key"] for item in sources}) == 4
    assert len(result["provenance"]["generated"]) == 26  # 6 Faces + 12 Edges + 8 Vertices, none filtered.
    assert result["provenance"]["max_precision_error_mm"] <= 1e-9
    target_plane = independent_target_plane(case)
    for name, vector in (("origin_mm", target_plane.origin), ("x_dir", target_plane.xDir), ("normal", target_plane.zDir)):
        assert math.dist(result["plane_frame"][name], vector.toTuple()) <= 1e-9
    parents = native.Faces() + native.Edges() + native.Vertices()

    def raw_contributors(member, relation):
        return [parent for parent in parents if any(cq.Shape.cast(descendant).isSame(member)
            for descendant in topology._history_shapes(getattr(operation, relation)(parent.wrapped)))]

    if operation is not None:
        actual = cq.Shape.cast(operation.Shape())
        assert operation.IsDone() and len(actual.Edges()) == len(actual.Vertices()) == 4
        assert all(any(member.isSame(output) for output in actual.Edges() + actual.Vertices()) for member in shape.Edges() + shape.Vertices())
        raw_history = []
        outputs = shape.Edges() + shape.Vertices()
        for parent in parents:
            row = {"parent_shape_type": parent.ShapeType(), "parent_source": topology.describe(native, parent)}
            for relation in ("Generated", "Modified"):
                row[relation.lower()] = [{"shape_type": cq.Shape.cast(descendant).ShapeType(),
                    "actual_output_indices": [index for index, member in enumerate(outputs) if cq.Shape.cast(descendant).isSame(member)]}
                    for descendant in topology._history_shapes(getattr(operation, relation)(parent.wrapped))]
            raw_history.append(row)
        write(case["path"] / "independent-same-operation-builder.json", {"is_done": True,
            "parent_count": len(parents), "root_history": raw_history, "actual_edge_count": 4, "actual_vertex_count": 4,
            "independent_target_frame": {"origin_mm": target_plane.origin.toTuple(), "x_dir": target_plane.xDir.toTuple(),
                                         "normal": target_plane.zDir.toTuple()}})
    for item in endpoints:
        key, vertex = item["source"]["endpoint_source_key"], item["vertex"]
        status, recovered = topology.resolve(shape, "vertex", key)
        assert status == "unique" and recovered.isSame(vertex)
        assert topology.resolve(native, "vertex", key) == ("missing", None)
        adjacent = [component for component in components if key in component["source"]["endpoint_source_keys"]]
        assert len(adjacent) == 2
        assert all(any(vertex.isSame(member) for member in component["edge"].Vertices()) for component in adjacent)
        assert math.dist(target_plane.toWorldCoords(cq.Vector(*item["point"], 0)).toTuple(), vertex.Center().toTuple()) <= 1e-9
        if operation is not None:
            status, axis = topology.resolve(native, "edge", item["source"]["source_axial_edge_key"])
            assert status == "unique"
            generated = raw_contributors(vertex, "Generated")
            assert len(generated) == 1 and generated[0].isSame(axis)
            assert not raw_contributors(vertex, "Modified")
        # Both entity endpoints are the single canonical UV object, not separately recomputed near copies.
        for component in adjacent:
            slot = component["source"]["endpoint_source_keys"].index(key)
            assert component["geometry"][("start", "end")[slot]] is item["point"]
    for item in components:
        source = item["source"]
        assert source["endpoint_source_keys"] == sorted(source["endpoint_source_keys"])
        assert len(set(source["endpoint_source_keys"])) == 2
        status, recovered = topology.resolve(shape, "edge", source["component_source_key"])
        assert status == "unique" and recovered.isSame(item["edge"])
        assert topology.resolve(native, "edge", source["component_source_key"]) == ("missing", None)
        assert topology.resolve(shape, "face", source["source_face_key"]) == ("missing", None)
        assert item["ancestor_on1_matches_fixed_source_face"]
        if operation is not None:
            status, face = topology.resolve(native, "face", source["source_face_key"])
            assert status == "unique"
            generated = raw_contributors(item["edge"], "Generated")
            assert len(generated) == 1 and generated[0].isSame(face)
            assert not raw_contributors(item["edge"], "Modified")
            ancestor = TopoDS_Face()
            assert operation.HasAncestorFaceOn1(item["edge"].wrapped, ancestor) and ancestor.IsSame(face.wrapped)
    write(case["path"] / "accepted-provenance.json", {"source": result["source"], "plane_frame": result["plane_frame"],
          "components": [{"source": item["source"], "geometry": item["geometry"]} for item in components],
          "endpoints": [{key: value for key, value in item.items() if key != "vertex"} for item in endpoints],
          "provenance": result["provenance"]})


def assert_material(case, result):
    face = cq.Face.makeFromWires(result["wire"])
    operation = BRepPrimAPI_MakePrism(face.wrapped, cq.Vector(*result["plane_frame"]["normal"]).wrapped, True)
    operation.Build()
    assert operation.IsDone()
    thin = cq.Shape.cast(operation.Shape())
    root_plane = case["independent_plane"]
    distance = (case["section_point"] - root_plane.origin).dot(root_plane.zDir)
    backwards = cq.Vector(*result["plane_frame"]["normal"]).dot(root_plane.zDir) < 0
    width, depth, _ = case["sizes"]
    points = case["authored_points"]
    rectangle = points == [[0, 0], [width, 0], [width, depth], [0, depth]]
    # Independent authored polygon/Box, without deriving coordinates from Section geometry.
    expected = (cq.Workplane(root_plane).box(width, depth, 1, centered=(False, False, False)).val() if rectangle
                else cq.Workplane(root_plane).polyline(points).close().extrude(1).val())
    area = abs(math.fsum(a[0] * b[1] - a[1] * b[0] for a, b in zip(points, points[1:] + points[:1]))) / 2
    expected = expected.translate(root_plane.zDir * (distance - (1 if backwards else 0)))
    cq.exporters.export(case["native"], str(case["path"] / "native-root.step"))
    cq.exporters.export(result["shape"], str(case["path"] / "actual-section.step"))
    step_path = case["path"] / "actual-section-thin.step"
    cq.exporters.export(thin, str(step_path))
    step = cq.importers.importStep(str(step_path)).val()
    material = []
    for label, actual in (("memory", thin), ("STEP", step)):
        assert actual.isValid() and len(actual.Solids()) == 1
        assert BRepAlgoAPI_Check(actual.wrapped, False, True).IsValid()
        differences = [actual.cut(expected).Volume(), expected.cut(actual).Volume()]
        error = abs(actual.Volume() - area)
        assert max(differences) <= 1e-8 and error <= 1e-8
        material.append({"kind": label, "volume_mm3": actual.Volume(), "independent_volume_error_mm3": error,
                         "bidirectional_material_difference_mm3": differences})
    write(case["path"] / "actual-material.json", {"comparisons": material,
          "STEP_sha256": hashlib.sha256(step_path.read_bytes()).hexdigest(), "independent_authored_points_mm": points,
          "independent_area_mm2": area, "thin_length_mm": 1, "reference_kind": "Box" if rectangle else "authored polygon prism"})


POSITIVE_CASES = [
    ("base", {}), ("plane-move", {"distance": 3}),
    ("parameter-change", {"width": 26, "depth": 14, "height": 8, "distance": 5}),
    ("anti-parallel", {"anti": True}), ("author-order", {"order": (2, 0, 3, 1)}),
    ("reverse-extrude", {"reverse": True}), ("XZ-axis", {"plane": "XZ"}), ("YZ-axis", {"plane": "YZ"}),
    ("offset-root", {"root_origin": (7, -4, 6)}),
    ("rotated-target", {"target_rotation": (0, 0, math.sin(.31), math.cos(.31)), "target_origin": (3, -2, 1)}),
    ("target-YZ", {"target_plane": "YZ", "target_rotation": (0, -math.sqrt(.5), 0, math.sqrt(.5))}),
    ("sloped-quadrilateral", {"points": [[0, 0], [20, 0], [17, 10], [3, 8]]}),
    ("concave-quadrilateral", {"points": [[0, 0], [20, 0], [5, 4], [0, 10]]}),
]


@pytest.mark.parametrize("name,options", POSITIVE_CASES, ids=[item[0] for item in POSITIVE_CASES])
def test_real_new_shared_sources_and_independent_memory_step_material(evidence, name, options, monkeypatch):
    case = native_case(evidence, **options)
    before, native_sources = deepcopy(case["project"]), dict(topology.entries(case["native"]))
    original, operations = sketch_section.BRepAlgoAPI_Section, []

    def observed(*args):
        operation = original(*args)
        operations.append(operation)
        return operation

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", observed)
    result = resolve(case)
    assert len(operations) == 1
    assert case["project"] == before and topology.entries(case["native"]) == native_sources
    assert_sources(case, result, operations[0])
    assert_material(case, result)


def test_role_keys_remain_stable_without_coordinates_or_entity_order(evidence):
    signatures = []
    for name, options in POSITIVE_CASES[:5]:
        case = native_case(evidence / name, **options)
        result = resolve(case)
        signatures.append(([item["source"] for item in result["components"]], [item["source"] for item in result["endpoints"]]))
    assert all(signature == signatures[0] for signature in signatures)
    write(evidence / "stable-identities.json", {"cases": [item[0] for item in POSITIVE_CASES[:5]], "sources": signatures[0]})


def test_explicit_operation_and_target_creator_replace_all_new_member_keys(evidence):
    case = native_case(evidence)
    first = resolve(case)
    other = resolve(case, operation_id="independent-new-operation")
    first_keys = {item["source"]["component_source_key"] for item in first["components"]} | {item["source"]["endpoint_source_key"] for item in first["endpoints"]}
    other_keys = {item["source"]["component_source_key"] for item in other["components"]} | {item["source"]["endpoint_source_key"] for item in other["endpoints"]}
    assert first_keys.isdisjoint(other_keys)
    old_target = deepcopy(case["target"])
    case["target"]["created_at"] = RECREATED
    with pytest.raises(cad.GeometryFailure, match="invalid_section_target"):
        resolve(case, target=old_target)
    new = resolve(case)
    assert first_keys.isdisjoint({item["source"]["component_source_key"] for item in new["components"]}
                                | {item["source"]["endpoint_source_key"] for item in new["endpoints"]})


@pytest.mark.parametrize("author", ["feature", "profile"])
def test_recreated_native_producer_refuses_old_source_and_creates_new_roles(evidence, author):
    old = native_case(evidence / "old")
    fresh = native_case(evidence / "new", **{author + "_created": RECREATED})
    with pytest.raises(cad.GeometryFailure, match="invalid_section_source"):
        resolve(fresh, source=old["source"])
    first, second = resolve(old), resolve(fresh)
    assert {item["source"]["component_source_key"] for item in first["components"]}.isdisjoint(
        {item["source"]["component_source_key"] for item in second["components"]})
    assert {item["source"]["endpoint_source_key"] for item in first["endpoints"]}.isdisjoint(
        {item["source"]["endpoint_source_key"] for item in second["endpoints"]})


@pytest.mark.parametrize("operation", [None, "", 7])
def test_operation_identity_is_mandatory(evidence, operation):
    case = native_case(evidence)
    with pytest.raises(cad.GeometryFailure, match="invalid_section_operation"):
        resolve(case, operation_id=operation)


@pytest.mark.parametrize("fault", ["missing-key-list", "three", "duplicate", "non-string", "foreign-side", "missing-root-creator"])
def test_explicit_four_current_face_and_creator_contract(evidence, fault):
    case = native_case(evidence)
    source = deepcopy(case["source"])
    if fault == "missing-key-list":
        source.pop("source_face_keys")
    elif fault == "three":
        source["source_face_keys"].pop()
    elif fault == "duplicate":
        source["source_face_keys"][0] = source["source_face_keys"][1]
    elif fault == "non-string":
        source["source_face_keys"][0] = None
    elif fault == "foreign-side":
        source["source_face_keys"][0] = topology.source_key("unrelated-parent")
    else:
        source.pop("source_feature_created_at")
    with pytest.raises(cad.GeometryFailure, match="invalid_section_source"):
        resolve(case, source=source)


@pytest.mark.parametrize("fault", ["upstream-dependency", "target-definition", "import", "root-derived", "wrong-root-type", "wrong-definition"])
def test_only_independent_native_four_line_root_can_author_the_loop(evidence, fault):
    case = native_case(evidence)
    project = deepcopy(case["project"])
    if fault == "upstream-dependency":
        project["features"][0]["depends_on"] = ["earlier"]
    elif fault == "target-definition":
        project["features"][0]["target_definition_id"] = "native"
    elif fault == "import":
        project["part_definitions"][0]["import_id"] = "imported"
    elif fault == "root-derived":
        project["sketches"][0]["constraints"].append({"kind": "model_projection"})
    elif fault == "wrong-root-type":
        project["sketches"][0]["entities"][0]["type"] = "arc"
    else:
        project["part_definitions"][0]["source_part_id"] = "unrelated"
    with pytest.raises(cad.GeometryFailure, match="invalid_section_source"):
        resolve(case, project=project)


@pytest.mark.parametrize("fault", ["topology-datum", "invalid-datum", "missing-datum", "bad-quaternion", "stale-target", "missing-target"])
def test_independent_current_effective_target_plane_contract(evidence, fault):
    case = native_case(evidence)
    datums, project = deepcopy(case["context"]["datums"]), deepcopy(case["project"])
    key = ("native", "section-plane")
    if fault == "topology-datum":
        datums[key]["topology_source"] = {"kind": "face"}
    elif fault == "invalid-datum":
        datums[key]["status"] = "invalid"
    elif fault == "missing-datum":
        datums.pop(key)
    elif fault == "bad-quaternion":
        datums[key]["pose"]["rotation_xyzw"] = [0, 0, 0, 2]
    elif fault == "stale-target":
        project["sketches"][1]["created_at"] = RECREATED
    else:
        project["sketches"].pop()
    with pytest.raises(cad.GeometryFailure, match="section_(datum|target)|sketch_datum"):
        resolve(case, project=project, datums=datums)


@pytest.mark.parametrize("distance", [0, 4, 5, -1, 5e-10, 4 - 5e-10], ids=["start-common", "end-common", "outside-end", "outside-start", "start-rim", "end-rim"])
def test_actual_common_outside_and_rim_sections_gain_no_new_identity(evidence, distance):
    case = native_case(evidence, distance=distance)
    _, actual = inspect_actual(case)
    if distance in (0, 4):
        assert len(actual.Edges()) == 4 and all(any(edge.isSame(member) for member in case["native"].Edges()) for edge in actual.Edges())
    elif distance in (-1, 5):
        assert not actual.Edges()
    with pytest.raises(cad.GeometryFailure, match="invalid_section_curve|unsupported_section_plane") as rejected:
        resolve(case)
    write(evidence / "rejection.json", {"distance": distance, "error": str(rejected.value)})


def test_actual_tilted_plane_complete_four_axis_crossing_resolves(evidence, monkeypatch):
    case = native_case(evidence, target_rotation=(math.sin(.05), 0, 0, math.cos(.05)))
    _, actual = inspect_actual(case)
    assert len(actual.Edges()) == len(actual.Vertices()) == 4 and actual.isValid()
    operations = []
    original = sketch_section.BRepAlgoAPI_Section

    def capture(*args, **kwargs):
        operation = original(*args, **kwargs)
        operations.append(operation)
        return operation

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", capture)
    result = resolve(case)
    assert_sources(case, result, operations[-1])


@pytest.mark.parametrize("fault", ["missing-side", "ambiguous-side", "missing-axis", "ambiguous-axis", "duplicate-axis"])
def test_unique_native_sources_are_required_on_actual_parents(evidence, fault):
    case = native_case(evidence)
    native = topology.copy(case["native"])
    before = dict(topology.entries(case["native"]))
    sources = dict(topology.entries(native))
    if "side" in fault:
        _, member = topology.resolve(native, "face", case["source"]["source_face_keys"][0])
    else:
        key = topology.source_key("prism", "root", "root-profile", [CREATED, CREATED], "vertex", ["side0", "side3"])
        status, member = topology.resolve(native, "edge", key)
        assert status == "unique"
    if fault.startswith("missing"):
        sources.pop(member)
    elif fault == "duplicate-axis":
        other_key = topology.source_key("prism", "root", "root-profile", [CREATED, CREATED], "vertex", ["side0", "side1"])
        _, other = topology.resolve(native, "edge", other_key)
        sources[other] = sources[member]
    else:
        sources[member] = (sources[member][0], True)
    topology.attach(native, sources)
    with pytest.raises(cad.GeometryFailure, match="missing_section_source|ambiguous_section_source|ambiguous_section_endpoint") as rejected:
        resolve(case, native=native)
    assert topology.entries(case["native"]) == before
    write(evidence / "source-fault.json", {"fault": fault, "error": str(rejected.value), "actual_parent": topology.describe(native, member)})


def test_real_solver_weld_valid_geometry_still_refuses_ambiguous_axial_authors(evidence):
    case = native_case(evidence, solver_weld=True)
    builder, actual = inspect_actual(case)
    assert case["native"].isValid() and len(case["native"].Faces()) == 6
    assert actual.isValid() and len(actual.Edges()) == len(actual.Vertices()) == 4
    parents = [parent for parent in case["native"].Edges() if any(
        any(cq.Shape.cast(descendant).isSame(vertex) for vertex in actual.Vertices())
        for descendant in topology._history_shapes(builder.Generated(parent.wrapped)))]
    assert len(parents) == 4
    descriptors = [topology.describe(case["native"], parent) for parent in parents]
    assert all(item["source_status"] == "ambiguous" and len(item["source_keys"]) == 1 for item in descriptors)
    with pytest.raises(cad.GeometryFailure, match="ambiguous_section_endpoint") as rejected:
        resolve(case)
    write(evidence / "real-weld-boundary.json", {"gap_mm": 5e-7, "axial_parent_descriptors": descriptors, "error": str(rejected.value)})


@pytest.mark.parametrize("extra", ["isolated-vertex", "same-plane-face", "coordinate-copies"])
def test_actual_output_member_guard_refuses_extra_and_coincident_distinct_shapes(evidence, monkeypatch, extra):
    case = native_case(evidence)
    original, observed = sketch_section.BRepAlgoAPI_Section, {}

    class FaultedOutput:
        def __init__(self, *args):
            self.builder = original(*args)

        def __getattr__(self, name):
            return getattr(self.builder, name)

        def Shape(self):
            actual = cq.Shape.cast(self.builder.Shape())
            if extra == "coordinate-copies":
                output = cq.Compound.makeCompound([cq.Edge.makeLine(edge.startPoint(), edge.endPoint()) for edge in actual.Edges()])
                assert len(output.Edges()) == 4 and len(output.Vertices()) == 8
                assert all(not edge.isSame(parent) for edge in output.Edges() for parent in actual.Edges())
            else:
                addition = cq.Vertex.makeVertex(1, 2, 9) if extra == "isolated-vertex" else cq.Face.makeFromWires(cq.Wire.assembleEdges(actual.Edges()))
                output = cq.Compound.makeCompound([actual, addition])
            observed.update(edge_count=len(output.Edges()), vertex_count=len(output.Vertices()), face_count=len(output.Faces()), builder_done=self.builder.IsDone())
            return output.wrapped

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", FaultedOutput)
    with pytest.raises(cad.GeometryFailure, match="invalid_section_curve") as rejected:
        resolve(case)
    assert observed["builder_done"]
    write(evidence / "actual-output-fault.json", {"fault": extra, "actual": observed, "error": str(rejected.value)})


@pytest.mark.parametrize("fault", ["missing-face-generated", "missing-axis-generated", "false-ancestor", "modified-side", "modified-axis",
                                  "untracked-vertex-edge-contributor", "untracked-vertex-endpoint-contributor", "untracked-edge-contributor"])
def test_full_root_history_and_same_ancestor_reject_false_or_untracked_contributors(evidence, monkeypatch, fault):
    case = native_case(evidence)
    native = topology.copy(case["native"])
    _, side = topology.resolve(native, "face", case["source"]["source_face_keys"][0])
    axis_key = topology.source_key("prism", "root", "root-profile", [CREATED, CREATED], "vertex", ["side0", "side3"])
    _, axis = topology.resolve(native, "edge", axis_key)
    vertex = native.Vertices()[0]
    spare_key = topology.source_key("prism", "root", "root-profile", [CREATED, CREATED], "entity", "side0", "start")
    spare_status, spare_edge = topology.resolve(native, "edge", spare_key)
    assert spare_status == "unique"
    sources = dict(topology.entries(native))
    sources.pop(vertex, None)
    sources.pop(spare_edge, None)
    topology.attach(native, sources)
    assert topology.describe(native, vertex)["source_status"] == "untracked"
    assert topology.describe(native, spare_edge)["source_status"] == "untracked"
    original, observed = sketch_section.BRepAlgoAPI_Section, {}

    class FaultedHistory:
        def __init__(self, *args):
            self.builder = original(*args)

        def __getattr__(self, name):
            return getattr(self.builder, name)

        def Generated(self, parent):
            rows = self.builder.Generated(parent)
            if ((fault == "missing-face-generated" and parent.IsSame(side.wrapped))
                    or (fault == "missing-axis-generated" and parent.IsSame(axis.wrapped))):
                observed["mutation"] = "removed actual Generated parent"
                return TopTools_ListOfShape()
            wanted = vertex if fault.startswith("untracked-vertex") else spare_edge if fault == "untracked-edge-contributor" else None
            if wanted is not None and parent.IsSame(wanted.wrapped):
                mutated = TopTools_ListOfShape()
                for item in topology._history_shapes(rows):
                    mutated.Append(item)
                actual = cq.Shape.cast(self.builder.Shape())
                descendant = actual.Vertices()[0] if fault == "untracked-vertex-endpoint-contributor" else actual.Edges()[0]
                mutated.Append(descendant.wrapped)
                observed["mutation"] = "added actual descendant to untracked " + wanted.ShapeType()
                return mutated
            return rows

        def Modified(self, parent):
            wanted = side if fault == "modified-side" else axis if fault == "modified-axis" else None
            if wanted is not None and parent.IsSame(wanted.wrapped):
                observed["mutation"] = "Generated descendant also appears in Modified"
                return self.builder.Generated(parent)
            return self.builder.Modified(parent)

        def HasAncestorFaceOn1(self, edge, face):
            if fault == "false-ancestor":
                observed["mutation"] = "denied actual root ancestor"
                return False
            return self.builder.HasAncestorFaceOn1(edge, face)

    monkeypatch.setattr(sketch_section, "BRepAlgoAPI_Section", FaultedHistory)
    with pytest.raises(cad.GeometryFailure, match="ambiguous_section_(provenance|endpoint)") as rejected:
        resolve(case, native=native)
    assert observed["mutation"]
    write(evidence / "full-history-fault.json", {"fault": fault, "observed": observed, "error": str(rejected.value)})


def test_wire_assembly_cannot_replace_actual_section_members_with_coordinate_copies(evidence, monkeypatch):
    case = native_case(evidence)
    original, observed = cq.Wire.assembleEdges, {}

    def rewritten(edges):
        result = original([cq.Edge.makeLine(edge.startPoint(), edge.endPoint()) for edge in edges])
        assert result.isValid() and result.IsClosed()
        observed.update(edge_count=len(result.Edges()), vertex_count=len(result.Vertices()),
                        actual_edges_retained=all(any(member.isSame(edge) for edge in edges) for member in result.Edges()))
        return result

    monkeypatch.setattr(cq.Wire, "assembleEdges", rewritten)
    with pytest.raises(cad.GeometryFailure, match="invalid_section_curve.*retain the actual") as rejected:
        resolve(case)
    assert observed == {"edge_count": 4, "vertex_count": 4, "actual_edges_retained": False}
    write(evidence / "wire-rewrite-fault.json", {"actual": observed, "error": str(rejected.value)})
