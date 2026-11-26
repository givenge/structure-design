"""Root-stage, source-authoritative orthogonal projections for finite LINE edges."""

from copy import deepcopy
from hashlib import sha256
import math
import tempfile

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Curve

from . import topology


class ResolvedProjectionSketch(dict):
    """An in-process resolution; serialized coordinates alone are not authority."""

    def __init__(self, value, entity_ids, plane_frame):
        super().__init__(value)
        self.projection_entity_ids = frozenset(entity_ids)
        self.plane_frame = plane_frame


def projection_constraints(sketch):
    return [item for item in sketch.get("constraints", []) if item.get("kind") == "model_projection"]


def section_constraints(sketch):
    return [item for item in sketch.get("constraints", []) if item.get("kind") == "model_section"]


def derived_constraints(sketch):
    return [item for item in sketch.get("constraints", []) if item.get("kind") in ("model_projection", "model_section")]


def projection_source_for(constraint):
    if isinstance(constraint, dict):
        return constraint.get("projection_source") or constraint.get("section_source")
    return constraint.projection_source or constraint.section_source


def section_loop_input(source):
    """The native loop bridge receives fixed parent roles, not serialized geometry."""
    return {**{field: source[field] for field in ("definition_id", "source_feature_id", "source_feature_created_at")},
            "source_face_keys": [item["source_face_key"] for item in source["components"]]}


def _root_contract(project, sketch, source, curve_type=None):
    from .cad import GeometryFailure

    fid = source["source_feature_id"]
    feature = next((item for item in project.get("features", []) if item["feature_id"] == fid), None)
    definition = next((item for item in project.get("part_definitions", [])
                       if item["definition_id"] == source["definition_id"]), None)
    if (feature is None or feature["type"] != "extrude" or feature.get("depends_on")
            or feature.get("target_definition_id") is not None
            or feature.get("created_at") != source["source_feature_created_at"]
            or definition is None or definition.get("source_part_id") != fid
            or definition.get("import_id") is not None or definition.get("kind") != "manufactured"
            or sketch.get("datum_definition_id") != definition["definition_id"]):
        raise GeometryFailure("invalid_projection_source: expected the same native extrusion root and creation identity", fid)
    root_sketch = next((item for item in project.get("sketches", [])
                        if item["sketch_id"] == feature["parameters"]["sketch_id"]), None)
    profile = [item for item in (root_sketch or {}).get("entities", []) if not item.get("construction")]
    profile_types = sorted(item["type"] for item in profile)
    if (root_sketch is None or root_sketch["sketch_id"] == sketch["sketch_id"]
            or derived_constraints(root_sketch) or len(root_sketch["entities"]) != len(profile)
            or profile_types not in (["line"] * 4, ["circle"], ["arc", "line"])
            or curve_type is not None and profile_types != {"line": ["line"] * 4, "circle": ["circle"],
                                                          "ellipse": ["circle"], "arc": ["arc", "line"]}[curve_type]):
        raise GeometryFailure("invalid_projection_source: producer requires an independent four-LINE, one-CIRCLE or ARC-and-chord profile", fid)
    for consumer in project.get("features", []):
        parameters = consumer.get("parameters", {})
        consumed = {parameters[key] for key in ("sketch_id", "profile_sketch_id", "path_sketch_id")
                    if isinstance(parameters.get(key), str)} | set(parameters.get("section_sketch_ids", []))
        if sketch["sketch_id"] in consumed and (consumer["feature_id"] == fid
                                                or fid not in consumer.get("depends_on", [])
                                                or consumer.get("target_definition_id") is not None):
            raise GeometryFailure("invalid_projection_dependencies: consumer must depend on its upstream native root", consumer["feature_id"])
    return feature, definition


def _line_endpoints(shape, edge, keys=None):
    from .cad import GeometryFailure

    curve = BRepAdaptor_Curve(edge.wrapped)
    first, last = curve.FirstParameter(), curve.LastParameter()
    if (edge.geomType() != "LINE" or edge.IsClosed() or len(edge.Vertices()) != 2
            or not all(math.isfinite(value) for value in (first, last)) or last <= first):
        raise GeometryFailure("invalid_projection_curve: source must be a finite nondegenerate LINE")
    return _finite_endpoints(shape, edge, curve, keys)


def _finite_endpoints(shape, edge, curve, keys=None):
    from .cad import GeometryFailure

    if keys is None:
        keys = []
        for vertex in edge.Vertices():
            description = topology.describe(shape, vertex)
            if description["source_status"] != "unique" or len(description["source_keys"]) != 1:
                raise GeometryFailure("ambiguous_projection_endpoint: both source vertices require unique author identities")
            keys.append(description["source_keys"][0])
        keys.sort()
    if len(keys) != 2 or keys[0] == keys[1]:
        raise GeometryFailure("invalid_projection_endpoint: two distinct endpoint identities are required")
    points = []
    for key in keys:
        status, vertex = topology.resolve(shape, "vertex", key)
        if status != "unique":
            raise GeometryFailure(f"{status}_projection_endpoint: source vertex {key} cannot be uniquely recovered")
        if not any(vertex.wrapped.IsSame(member.wrapped) for member in edge.Vertices()):
            raise GeometryFailure("missing_projection_endpoint: source vertex no longer belongs to the parent edge")
        points.append(vertex.Center().toTuple())
    actual = [curve.Value(parameter) for parameter in (curve.FirstParameter(), curve.LastParameter())]
    actual = [(point.X(), point.Y(), point.Z()) for point in actual]
    if min(max(math.dist(a, b) for a, b in zip(actual, ordered))
           for ordered in (points, list(reversed(points)))) > 1e-9:
        raise GeometryFailure("invalid_projection_precision: source trim and actual vertices exceed 1e-9 mm")
    return list(keys), points


def _source_curve(shape, edge, keys=None):
    from .cad import GeometryFailure

    if edge.geomType() == "LINE":
        keys, points = _line_endpoints(shape, edge, keys)
        return {"type": "line", "keys": keys, "points": points}
    curve = BRepAdaptor_Curve(edge.wrapped)
    first, last = curve.FirstParameter(), curve.LastParameter()
    if (edge.geomType() != "CIRCLE" or not all(math.isfinite(value) for value in (first, last))
            or not 0 < last - first <= math.tau + 1e-12):
        raise GeometryFailure("invalid_projection_curve: source must be a finite LINE, complete CIRCLE or finite circular ARC")
    circle = curve.Circle()
    center = circle.Location()
    center = [center.X(), center.Y(), center.Z()]
    radius = circle.Radius()
    axis = circle.Axis().Direction()
    axis = [axis.X(), axis.Y(), axis.Z()]
    if not all(math.isfinite(value) for value in (*center, radius, *axis)) or radius <= 1e-9:
        raise GeometryFailure("invalid_projection_curve: actual Circle support is degenerate")
    complete = edge.IsClosed() and abs(last - first - math.tau) <= 1e-12
    if complete:
        if keys not in (None, []):
            raise GeometryFailure("invalid_projection_endpoint: complete CIRCLE has no semantic endpoint roles")
        result = {"type": "circle", "keys": [], "points": []}
    else:
        if edge.IsClosed() or len(edge.Vertices()) != 2 or not 0 < last - first < math.tau:
            raise GeometryFailure("invalid_projection_curve: circular ARC requires two real finite trim vertices")
        keys, points = _finite_endpoints(shape, edge, curve, keys)
        midpoint = curve.Value((first + last) / 2)
        result = {"type": "arc", "keys": keys, "points": [points[0], [midpoint.X(), midpoint.Y(), midpoint.Z()], points[1]]}
    result.update(center=center, radius=radius, axis=axis, curve=curve)
    return result


def _target_frame(project, sketch, shape, datums, step_sources):
    from .cad import GeometryFailure, _datum_sketch_plane_frame, _recover_datum

    definition_id, datum_id = sketch.get("datum_definition_id"), sketch.get("datum_id")
    datum = datums.get((definition_id, datum_id))
    if not datum or datum.get("kind") != "plane" or datum.get("status") != "valid":
        raise GeometryFailure("invalid_projection_datum: target requires a valid plane Datum", f"sketch:{sketch['sketch_id']}")
    if datum.get("topology_source"):
        recovered = _recover_datum(shape, definition_id, datum, project, step_sources)
        if recovered["status"] != "unique":
            raise GeometryFailure(f"{recovered['status']}_projection_datum: target must resolve on the declared root stage: {recovered['reason']}",
                                  f"sketch:{sketch['sketch_id']}")
    return _datum_sketch_plane_frame(sketch, datum, project["current_version"])


def _frame_axes(frame):
    from .cad import GeometryFailure

    origin, x, normal = (frame[key] for key in ("origin_mm", "x_dir", "normal"))
    y = (normal[1] * x[2] - normal[2] * x[1], normal[2] * x[0] - normal[0] * x[2],
         normal[0] * x[1] - normal[1] * x[0])
    if (any(not math.isfinite(value) for values in (origin, x, normal) for value in values)
            or any(abs(math.hypot(*axis) - 1) > 1e-8 for axis in (x, y, normal))
            or abs(math.fsum(a * b for a, b in zip(x, normal))) > 1e-8):
        raise GeometryFailure("invalid_projection_datum: target frame is not orthonormal")
    return origin, x, y, normal


def _project_uv(points, frame, *, bounded=True):
    from .cad import GeometryFailure

    origin, x, y, _ = _frame_axes(frame)
    projected = []
    for point in points:
        relative = [value - base for value, base in zip(point, origin)]
        projected.append([math.fsum(a * b for a, b in zip(relative, axis)) for axis in (x, y)])
    if any(not math.isfinite(value) or bounded and abs(value) > 10000 for point in projected for value in point):
        raise GeometryFailure("invalid_projection_geometry: projected coordinates are outside ±10000 mm")
    return projected


def _project_points(points, frame):
    from .cad import GeometryFailure

    projected = _project_uv(points, frame)
    if math.dist(*projected) <= 1e-9:
        raise GeometryFailure("invalid_projection_geometry: projected LINE is degenerate or outside ±10000 mm")
    try:
        edge = cq.Edge.makeLine(cq.Vector(*projected[0], 0), cq.Vector(*projected[1], 0))
    except Exception as error:
        if isinstance(error, (ValueError, RuntimeError)) or type(error).__module__.startswith("OCP"):
            raise GeometryFailure("invalid_projection_precision: kernel cannot represent the projected LINE") from error
        raise
    if any(math.dist(actual.toTuple()[:2], expected) > 1e-9
           for actual, expected in zip((edge.startPoint(), edge.endPoint()), projected)):
        raise GeometryFailure("invalid_projection_precision: actual projected vertices exceed 1e-9 mm")
    return projected


def _project_curve(shape, edge, keys, frame):
    from .arc_geometry import arc_parameters
    from .cad import GeometryFailure
    from .sketch_solver import circular_arc_edge, _arc_point_at, _verify_arc_points

    source = _source_curve(shape, edge, keys)
    if source["type"] == "line":
        start, end = _project_points(source["points"], frame)
        return {"type": "line", "start": start, "end": end}
    origin, x, y, normal = _frame_axes(frame)
    axis = source["axis"]
    cross = (axis[1] * normal[2] - axis[2] * normal[1], axis[2] * normal[0] - axis[0] * normal[2],
             axis[0] * normal[1] - axis[1] * normal[0])
    if math.hypot(*cross) > 1e-12:
        raise GeometryFailure("unsupported_projection_plane: Circle axis must be parallel or antiparallel to the target normal")
    center = _project_uv([source["center"]], frame)[0]
    radius = source["radius"]
    result = {"type": source["type"]}
    if source["type"] == "circle":
        result.update(center=center, radius=radius)
        projected = cq.Edge.makeCircle(radius, cq.Vector(*center, 0), cq.Vector(0, 0, 1))
    else:
        start, through, end = _project_uv(source["points"], frame)
        result.update(start=start, through=through, end=end, support_circle={"center_mm": center, "radius_mm": radius})
        geometry = arc_parameters(start, through, end, result["support_circle"])
        if geometry is None or abs(abs(geometry["sweep"]) - (source["curve"].LastParameter() - source["curve"].FirstParameter())) > 1e-12:
            raise GeometryFailure("invalid_projection_precision: actual circular trim cannot be preserved")
        projected = circular_arc_edge(center, radius, geometry["start"], geometry["sweep"])
        _verify_arc_points(projected, [start, through, end], 0.5)
    if math.dist(projected.arcCenter().toTuple(), (*center, 0)) > 1e-9 or abs(projected.radius() - radius) > 1e-9:
        raise GeometryFailure("invalid_projection_precision: actual projected Circle support exceeds 1e-9 mm")
    plane = cq.Plane(cq.Vector(*origin), cq.Vector(*x), cq.Vector(*normal))
    placed = projected.moved(plane.location)
    curve = source["curve"]
    first_point = curve.Value(curve.FirstParameter())
    forward = source["type"] == "circle" or math.dist(source["points"][0], (first_point.X(), first_point.Y(), first_point.Z())) <= 1e-9
    local_circle = BRepAdaptor_Curve(projected.wrapped).Circle()
    for fraction in (0, 0.125, 0.25, 0.5, 0.75, 0.875, 1):
        source_fraction = fraction if forward else 1 - fraction
        point = curve.Value(curve.FirstParameter() + source_fraction * (curve.LastParameter() - curve.FirstParameter()))
        point = [point.X(), point.Y(), point.Z()]
        uv = _project_uv([point], frame, bounded=source["type"] == "arc")[0]
        if source["type"] == "circle":
            radial = cq.Vector(uv[0] - center[0], uv[1] - center[1], 0)
            parameter = math.atan2(radial.dot(cq.Vector(local_circle.YAxis().Direction())),
                                   radial.dot(cq.Vector(local_circle.XAxis().Direction())))
            actual = cq.Vector(BRepAdaptor_Curve(projected.wrapped).Value(parameter))
            world = cq.Vector(BRepAdaptor_Curve(placed.wrapped).Value(parameter))
        else:
            actual, world = _arc_point_at(projected, fraction), _arc_point_at(placed, fraction)
        distance = math.fsum((value - base) * n for value, base, n in zip(point, origin, normal))
        foot = [value - distance * n for value, n in zip(point, normal)]
        if math.dist(actual.toTuple(), (*uv, 0)) > 1e-9 or math.dist(world.toTuple(), foot) > 1e-9:
            raise GeometryFailure("invalid_projection_precision: actual placed circular trim exceeds 1e-9 mm")
    return result


def _projection_geometry_matches(first, second):
    if first["type"] != second["type"]:
        return False
    keys = {"line": ("start", "end"), "arc": ("start", "through", "end"), "circle": ("center",),
            "ellipse": ("center",)}[first["type"]]
    errors = [math.dist(first[key], second[key]) for key in keys]
    if first["type"] == "circle":
        errors.append(abs(first["radius"] - second["radius"]))
    if first["type"] == "ellipse":
        errors.extend((abs(first["major_radius"] - second["major_radius"]),
                       abs(first["minor_radius"] - second["minor_radius"]),
                       abs(math.remainder(first["rotation_degrees"] - second["rotation_degrees"], 360))))
    if first["type"] == "arc":
        a, b = first["support_circle"], second["support_circle"]
        errors.extend((math.dist(a["center_mm"], b["center_mm"]), abs(a["radius_mm"] - b["radius_mm"])))
    return all(math.isfinite(error) and error <= 1e-9 for error in errors)


def resolve_projected_sketch(project, sketch, root_shapes, datums, step_sources):
    from .cad import GeometryFailure

    resolved = deepcopy(dict(sketch))
    entities = {item["entity_id"]: item for item in resolved["entities"]}
    ids, frame = set(), None
    for constraint in derived_constraints(resolved):
        source = projection_source_for(constraint)
        loop = constraint["kind"] == "model_section" and "components" in source
        section_curve = ("line" if loop else "ellipse" if source.get("curve_type") == "ellipse" else "circle") if constraint["kind"] == "model_section" else None
        _root_contract(project, resolved, source, section_curve)
        shape = root_shapes.get(source["source_feature_id"])
        if shape is None:
            raise GeometryFailure("unresolved_projection_source: upstream root shape is not ready", source["source_feature_id"])
        if loop:
            from .domain import SketchSectionLoopSource
            from .sketch_section import resolve_line_section_loop
            checked = SketchSectionLoopSource.model_validate(source).model_dump()
            section = resolve_line_section_loop(project, resolved, section_loop_input(checked), shape, datums, step_sources,
                                                operation_id=constraint["constraint_id"])
            components = checked["components"]
            actual_sources = [item["source"] for item in section["components"]]
            saved_sources = [{key: item[key] for key in ("source_face_key", "component_source_key", "endpoint_source_keys")} for item in components]
            if (saved_sources != actual_sources or checked["endpoints"] != [item["source"] for item in section["endpoints"]]
                    or constraint["entity_ids"] != [item["entity_id"] for item in components]):
                raise GeometryFailure("invalid_section_identity: loop members must match the same operation, actual parents and target creation context")
            updates = [(item["entity_id"], actual["geometry"]) for item, actual in zip(components, section["components"])]
            current_frame = section["plane_frame"]
        elif constraint["kind"] == "model_section":
            from .sketch_section import resolve_circle_section, resolve_ellipse_section
            resolver = resolve_ellipse_section if section_curve == "ellipse" else resolve_circle_section
            section = resolver(project, resolved, source, shape, datums, step_sources,
                               operation_id=constraint["constraint_id"])
            if (section["source"]["component_source_key"] != source["component_source_key"]
                    or section["source"].get("curve_type") != source.get("curve_type")):
                raise GeometryFailure("invalid_section_identity: component does not match its operation and target creation context")
            geometry, current_frame = section["geometry"], section["plane_frame"]
            updates = [(constraint["entity_ids"][0], geometry)]
        else:
            status, edge = topology.resolve(shape, "edge", source["source_key"])
            if status != "unique":
                raise GeometryFailure(f"{status}_projection_source: edge {source['source_key']} cannot be uniquely recovered", source["source_feature_id"])
            current_frame = _target_frame(project, resolved, shape, datums, step_sources)
            geometry = _project_curve(shape, edge, source["endpoint_source_keys"], current_frame)
            updates = [(constraint["entity_ids"][0], geometry)]
        if frame is not None and frame != current_frame:
            raise GeometryFailure("invalid_projection_datum: projection relations disagree on the target frame")
        frame = current_frame
        for entity_id, geometry in updates:
            entity = entities[entity_id]
            _root_contract(project, resolved, source, geometry["type"])
            if entity["type"] != geometry["type"] or entity_id in ids:
                raise GeometryFailure("invalid_projection_entity: each component requires one unique entity matching the actual source curve")
            entity.update(geometry)
            ids.add(entity_id)
    return ResolvedProjectionSketch(resolved, ids, frame)


def _live_context(project, root_id):
    from .cad import GeometryFailure, build_geometry

    selected = deepcopy(drawing_history_project(project))
    if project.get("rollback_before_feature_id") is not None and not any(
            item["feature_id"] == root_id and not item.get("suppressed", False) for item in selected["features"]):
        raise GeometryFailure("inactive_projection_source: source root is unavailable at the current history position", root_id)
    features = [item for item in selected["features"] if item["feature_id"] == root_id or root_id in item.get("depends_on", [])]
    feature_ids = {item["feature_id"] for item in features}
    if any(not set(item.get("depends_on", [])) <= feature_ids for item in features):
        raise GeometryFailure("unsupported_projection_stage: source body has dependencies on other roots", root_id)
    sketch_ids = set()
    for feature in features:
        parameters = feature.get("parameters", {})
        sketch_ids.update(parameters[key] for key in ("sketch_id", "profile_sketch_id", "path_sketch_id") if key in parameters)
        sketch_ids.update(parameters.get("section_sketch_ids", []))
    definitions = [item for item in selected.get("part_definitions", []) if item.get("source_part_id") == root_id]
    definition_ids = {item["definition_id"] for item in definitions}
    selected.update(features=features, rollback_before_feature_id=None,
                    sketches=[item for item in selected["sketches"] if item["sketch_id"] in sketch_ids],
                    part_definitions=definitions, instances=[item for item in selected.get("instances", [])
                                                            if item["definition_id"] in definition_ids], step_imports=[],
                    joints=[], assembly_mates=[])
    if any(item.get("parent_instance_id") for item in selected["instances"]):
        raise GeometryFailure("unsupported_projection_instance: native source requires an unnested placement", root_id)
    context = {}
    with tempfile.TemporaryDirectory(prefix="sketch-projection-") as directory:
        result = build_geometry(selected, directory, projection_context=context)
    if result["status"] != "success":
        raise GeometryFailure("projection_source_rebuild: " + "; ".join(result["diagnostics"]), root_id)
    return selected, context


def _capture_source(project, sketch, request, context, *, section_operation_id=None, _section_curve_type="circle"):
    from .cad import GeometryFailure, _edge_topology_signature, _face_topology_signature, _instance_shape
    from .domain import brep_reference_id

    root_id = request["source_feature_id"]
    section = section_operation_id is not None
    if section and _section_curve_type == "circle" and ("face_references" in request or "components" in request):
        from .domain import SketchSectionLoopSource
        from .sketch_section import resolve_line_section_loop
        references = request.get("face_references")
        if references is None:
            references = [{field: item[field] for field in ("entity_id", "reference_id", "fingerprint")} for item in request["components"]]
        if (not isinstance(references, list) or len(references) != 4
                or any(not isinstance(item, dict) or any(not isinstance(item.get(field), str) or not item[field]
                       for field in ("entity_id", "reference_id", "fingerprint")) for item in references)
                or len({item["entity_id"] for item in references}) != 4 or len({item["reference_id"] for item in references}) != 4):
            raise GeometryFailure("invalid_section_selection: four distinct entity/Face selection pairs are required", root_id)
        captured = [_capture_source(project, sketch, {**request, **item, "face_references": None, "curve_type": None}, context,
                       section_operation_id=section_operation_id, _section_curve_type="line") for item in references]
        common = {field: captured[0][field] for field in ("definition_id", "part_id", "source_feature_id", "source_feature_created_at", "design_version", "topology_origin")}
        parents = {item["source_face_key"]: (reference, item) for reference, item in zip(references, captured)}
        actual = resolve_line_section_loop(project, sketch, {**common, "source_face_keys": [item["source_face_key"] for item in captured]},
            context["shapes"][root_id], context["datums"], context["step_sources"], operation_id=section_operation_id)
        components = []
        for item in actual["components"]:
            reference, audited = parents[item["source"]["source_face_key"]]
            components.append({"entity_id": reference["entity_id"], **item["source"],
                               "reference_id": audited["reference_id"], "fingerprint": audited["fingerprint"]})
        return SketchSectionLoopSource.model_validate({**common, "components": components,
            "endpoints": [item["source"] for item in actual["endpoints"]]}).model_dump()
    kind = "face" if section else "edge"
    label = "section" if section else "projection"
    feature = next((item for item in project["features"] if item["feature_id"] == root_id), None)
    definition = next((item for item in project["part_definitions"] if item.get("source_part_id") == root_id), None)
    if feature is None or definition is None or request["design_version"] != project["current_version"]:
        raise GeometryFailure(f"stale_{label}_source: source root or current selection is missing", root_id)
    source = {"definition_id": definition["definition_id"], "part_id": request["part_id"],
              "source_feature_id": root_id, "source_feature_created_at": feature["created_at"],
              "reference_id": request["reference_id"], "fingerprint": request["fingerprint"],
              "design_version": request["design_version"], "topology_origin": None}
    _root_contract(project, sketch, source, _section_curve_type if section else None)
    if section and request.get("definition_id") != definition["definition_id"]:
        raise GeometryFailure("invalid_section_definition: selected Face must belong to the target native Definition", root_id)
    parts = (project.get("geometry") or {}).get("parts", [])
    part = next((item for item in parts if item["part_id"] == request["part_id"]), None)
    reference = next((item for item in (part or {}).get("topology_refs", [])
                      if item["reference_id"] == request["reference_id"]), None)
    instance = next((item for item in project.get("instances", []) if item["instance_id"] == request["part_id"]
                     and item["definition_id"] == definition["definition_id"]), None)
    if (reference is None or instance is None or reference.get("kind") != kind
            or reference.get("geometry_type") not in (("PLANE",) if section and _section_curve_type == "line" else ("CYLINDER",) if section else ("LINE", "CIRCLE")) or not reference.get("selectable")
            or reference.get("source_status") != "unique" or len(reference.get("source_keys", [])) != 1
            or reference["fingerprint"] != request["fingerprint"]
            or reference["design_version"] != project["current_version"]
            or request["reference_id"] != brep_reference_id(request["design_version"], request["part_id"], kind, request["fingerprint"])):
        selected_type = "PLANE side Face" if section and _section_curve_type == "line" else "CYLINDER Face" if section else "LINE or circular edge"
        raise GeometryFailure(f"invalid_{label}_selection: select one current unique native {selected_type}", root_id)
    key = reference["source_keys"][0]
    root_shape, final_shape = context["shapes"][root_id], context["bodies"][root_id]
    root_status, root_edge = topology.resolve(root_shape, kind, key)
    final_status, final_edge = topology.resolve(final_shape, kind, key)
    if root_status != "unique" or final_status != "unique":
        raise GeometryFailure(f"ambiguous_{label}_stage: selected {kind} is not unique on both root and final shapes", root_id)
    keys = []
    if section:
        required = "PLANE" if _section_curve_type == "line" else "CYLINDER"
        if root_edge.geomType() != required or final_edge.geomType() != required:
            raise GeometryFailure("unsupported_section_stage: selected side does not match the native extrusion Face type", root_id)
    else:
        captured = _source_curve(root_shape, root_edge)
        _root_contract(project, sketch, source, captured["type"])
        keys = captured["keys"]
        current = _source_curve(final_shape, final_edge, keys)
        if current["type"] != captured["type"] or root_edge.geomType() != reference["geometry_type"]:
            raise GeometryFailure("unsupported_projection_stage: selected curve no longer matches the complete root output", root_id)
    if not root_edge.wrapped.IsSame(final_edge.wrapped):
        raise GeometryFailure(f"unsupported_{label}_stage: selected {kind} was modified after the root output", root_id)
    placed = _instance_shape(topology.copy(final_shape), instance)
    status, world_edge = topology.resolve(placed, kind, key)
    signature = _face_topology_signature if section else _edge_topology_signature
    if status != "unique" or sha256(signature(world_edge)[0].encode()).hexdigest() != request["fingerprint"]:
        raise GeometryFailure(f"stale_{label}_selection: selected {kind} does not match the live current shape", root_id)
    source.update({"source_face_key" if section else "source_key": key, "endpoint_source_keys": keys})
    if section and _section_curve_type in ("circle", "ellipse"):
        from .sketch_section import resolve_circle_section, resolve_ellipse_section
        resolver = resolve_ellipse_section if _section_curve_type == "ellipse" else resolve_circle_section
        actual = resolver(project, sketch, source, root_shape, context["datums"], context["step_sources"],
                          operation_id=section_operation_id)
        source["component_source_key"] = actual["source"]["component_source_key"]
        if _section_curve_type == "ellipse":
            source["curve_type"] = "ellipse"
    return source


def preview_projected_sketch(payload):
    from .cad import GeometryFailure
    from .domain import Sketch, SketchSolveReport, now
    from .sketch_solver import _entity_from_edge, solve_sketch

    try:
        project, raw = deepcopy(payload["project"]), deepcopy(payload["sketch"])
        if project["current_version"] != payload["source_version"]:
            raise GeometryFailure("stale_projection_source: preview must use the current project version")
        request, section_request = payload.get("projection_request"), payload.get("section_request")
        if request is not None and section_request is not None:
            raise GeometryFailure("invalid_section_request: projection and section requests are mutually exclusive")
        sections = section_constraints(raw)
        if section_request is not None or sections:
            target = next((item for item in project["sketches"] if item["sketch_id"] == raw["sketch_id"]), None)
            if target is not None:
                raw["created_at"] = target["created_at"]
            elif section_request is not None and not sections:
                raw["created_at"] = raw["modified_at"] = now()
            if target is None:
                # Only this preview's temporary author context; no Project is persisted here.
                project["sketches"].append(deepcopy(raw))
        sources = derived_constraints(raw)
        root_ids = {projection_source_for(item)["source_feature_id"] for item in sources}
        if request is not None:
            root_ids.add(request["source_feature_id"])
        if section_request is not None:
            root_ids.add(section_request["source_feature_id"])
        if len(root_ids) != 1:
            raise GeometryFailure("invalid_projection_source: preview requires exactly one native root")
        _, context = _live_context(project, next(iter(root_ids)))
        if request is None and section_request is None:
            for constraint in sources:
                source = projection_source_for(constraint)
                if source["design_version"] == project["current_version"] and source.get("topology_origin") is None:
                    captured = _capture_source(project, raw, source, context,
                        section_operation_id=constraint["constraint_id"] if constraint["kind"] == "model_section" else None,
                        _section_curve_type=source.get("curve_type") or "circle")
                    if captured != source:
                        raise GeometryFailure("invalid_projection_selection: new relation does not match its captured source and endpoint roles")
        selected = section_request or request
        if selected is not None:
            loop = section_request is not None and "face_references" in selected
            selected_ids = [item["entity_id"] for item in selected["face_references"]] if loop else [selected["entity_id"]]
            if (any(item["entity_id"] in selected_ids for item in raw["entities"])
                    or any(item["constraint_id"] == selected["constraint_id"] for item in raw["constraints"])):
                raise GeometryFailure("invalid_projection_identity: new entity and relation IDs must be unused")
            source = _capture_source(project, raw, selected, context,
                                     section_operation_id=selected["constraint_id"] if section_request else None,
                                     _section_curve_type=selected.get("curve_type") or "circle" if section_request else "circle")
            frame = _target_frame(project, raw, context["shapes"][selected["source_feature_id"]],
                                  context["datums"], context["step_sources"])
            shape = context["shapes"][selected["source_feature_id"]]
            if section_request:
                from .sketch_section import resolve_circle_section, resolve_ellipse_section, resolve_line_section_loop
                if loop:
                    actual = resolve_line_section_loop(project, raw, section_loop_input(source), shape, context["datums"], context["step_sources"],
                                                       operation_id=selected["constraint_id"])
                    additions = [{"entity_id": item["entity_id"], **member["geometry"], "construction": True}
                                 for item, member in zip(source["components"], actual["components"])]
                else:
                    resolver = resolve_ellipse_section if selected.get("curve_type") == "ellipse" else resolve_circle_section
                    geometry = resolver(project, raw, source, shape, context["datums"], context["step_sources"],
                        operation_id=selected["constraint_id"])["geometry"]
                    additions = [{"entity_id": selected["entity_id"], **geometry, "construction": True}]
            else:
                geometry = _project_curve(shape, topology.resolve(shape, "edge", source["source_key"])[1], source["endpoint_source_keys"], frame)
                additions = [{"entity_id": selected["entity_id"], **geometry, "construction": True}]
            raw["entities"].extend(additions)
            raw["constraints"].append({"constraint_id": selected["constraint_id"], "kind": "model_section" if section_request else "model_projection",
                "entity_ids": [item["entity_id"] for item in additions], "value": None, "positions": None, "driving": True,
                "section_source" if section_request else "projection_source": source})
        raw = Sketch.model_validate(raw).model_dump()
        resolved = resolve_projected_sketch(project, raw, context["shapes"], context["datums"], context["step_sources"])
        report, _, edges = solve_sketch(resolved, return_entity_edges=True)
        report.update(datum_definition_id=raw["datum_definition_id"], datum_id=raw["datum_id"], plane_frame=resolved.plane_frame)
        loop_ids = {entity_id for item in derived_constraints(raw) if "components" in projection_source_for(item)
                    for entity_id in item["entity_ids"]}
        entities = []
        for item in Sketch.model_validate(resolved).entities:
            if item.entity_id not in edges:
                continue
            actual = _entity_from_edge(item, edges[item.entity_id])
            if item.entity_id in loop_ids:
                canonical = item.model_dump()
                if not _projection_geometry_matches(actual, canonical):
                    raise GeometryFailure("invalid_section_precision: solved LINE moved from its canonical shared native endpoints")
                # Curve evaluation can round each incident LINE differently; retain the single native Vertex UV.
                entities.append(canonical)
            else:
                entities.append(actual)
        result = {"source_version": payload["source_version"], "report": SketchSolveReport.model_validate(report).model_dump(), "entities": entities}
        if report["status"] not in ("contradictory", "invalid_geometry"):
            result["sketch"] = {**resolved, "entities": entities}
        return result
    except (GeometryFailure, ValueError, KeyError) as error:
        return {"source_version": payload.get("source_version"), "error": str(error)}


def drawing_history_project(project):
    """Prepare a drawing-only view without changing retained design inputs."""
    anchor = project.get("rollback_before_feature_id")
    if anchor is None or project.get("_drawing_history_prepared"):
        return project
    features = project.get("features", [])
    position = next((index for index, item in enumerate(features) if item["feature_id"] == anchor), None)
    if position is None:
        raise ValueError("Drawing rollback position must reference a retained feature")
    prefix = features[:position]

    def sketch_ids(items):
        return {value for feature in items for key in ("sketch_id", "profile_sketch_id", "path_sketch_id")
                if isinstance(value := feature.get("parameters", {}).get(key), str)} | {
            value for feature in items for value in feature.get("parameters", {}).get("section_sketch_ids", [])}

    consumed = sketch_ids([item for item in prefix if not item.get("suppressed", False)])
    suffix_only = sketch_ids(features[position:]) - consumed
    sketches = [item for item in project.get("sketches", []) if item["sketch_id"] in consumed
                or item["sketch_id"] not in suffix_only and not item.get("datum_id") and not derived_constraints(item)]
    part_ids = {item["part_id"] for item in (project.get("geometry") or {}).get("parts", [])}
    instances = [item for item in project.get("instances", []) if item["instance_id"] in part_ids]
    definition_ids = {item["definition_id"] for item in instances} | part_ids
    return {**project, "features": prefix, "sketches": sketches, "instances": instances,
            "part_definitions": [item for item in project.get("part_definitions", [])
                                 if item["definition_id"] in definition_ids],
            "_drawing_history_prepared": True,
            "_drawing_dormant_feature_ids": {item["feature_id"] for item in features[position:]},
            "_drawing_dormant_sketch_ids": {item["sketch_id"] for item in project.get("sketches", [])}
                                             - {item["sketch_id"] for item in sketches}}


def resolve_drawing_projections(project):
    """Rebuild sources before any drawing helper may solve a linked snapshot."""
    project = drawing_history_project(project)
    linked = [item for item in project.get("sketches", []) if derived_constraints(item)]
    if not linked:
        return project
    from .cad import GeometryFailure
    if (project.get("geometry") or {}).get("design_version") != project["current_version"]:
        raise GeometryFailure("stale_projection_drawing: linked sketches require same-version CAD")
    prepared = deepcopy(project)
    contexts = {}
    for sketch in linked:
        root_id = projection_source_for(derived_constraints(sketch)[0])["source_feature_id"]
        if root_id not in contexts:
            _, contexts[root_id] = _live_context(project, root_id)
    snapshots = []
    reports = project["geometry"].get("sketch_reports", [])
    for item in prepared["sketches"]:
        constraints = derived_constraints(item)
        if not constraints:
            snapshots.append(item)
            continue
        context = contexts[projection_source_for(constraints[0])["source_feature_id"]]
        resolved = resolve_projected_sketch(prepared, item, context["shapes"], context["datums"], context["step_sources"])
        original = {entity["entity_id"]: entity for entity in item["entities"]}
        if any(not _projection_geometry_matches(entity, original[entity["entity_id"]])
               for entity in resolved["entities"] if entity["entity_id"] in resolved.projection_entity_ids):
            raise GeometryFailure("stale_projection_drawing: stored linked coordinates do not match the current root", f"sketch:{item['sketch_id']}")
        matching = [report for report in reports if report.get("sketch_id") == item["sketch_id"]]
        if (len(matching) != 1 or matching[0].get("status") not in ("fully_constrained", "underconstrained", "overconstrained")
                or any(matching[0].get(key) != item.get(key) for key in ("plane", "origin", "datum_definition_id", "datum_id"))
                or any(type(matching[0].get(key)) is not int or matching[0][key] != len(item[items])
                       for key, items in (("entity_count", "entities"), ("constraint_count", "constraints")))):
            raise GeometryFailure("stale_projection_drawing: stored report does not match its linked sketch", f"sketch:{item['sketch_id']}")
        frame = matching[0].get("plane_frame")
        if frame is None or any(not math.isfinite(error := math.dist(frame[key], resolved.plane_frame[key])) or error > 1e-9
                                for key in ("origin_mm", "x_dir", "normal")):
            raise GeometryFailure("stale_projection_drawing: stored target frame does not match the current root", f"sketch:{item['sketch_id']}")
        snapshots.append(resolved)
    prepared["sketches"] = snapshots
    return prepared
