"""Native Section source bridges for audited Circle and four-LINE relations."""

import math

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.TopoDS import TopoDS_Face
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

from . import topology
from .sketch_projection import _frame_axes, _project_uv, _root_contract, _target_frame


def _context(project, sketch, source, root_shape, datums, step_sources, *, curve_type="circle"):
    from .cad import GeometryFailure

    fields = ("definition_id", "source_feature_id", "source_feature_created_at")
    if curve_type == "circle":
        fields += ("source_face_key",)
    if not isinstance(source, dict) or any(not isinstance(source.get(key), str) or not source[key] for key in fields):
        raise GeometryFailure("invalid_section_source: explicit native root creation and side Face identity are required")
    target = next((item for item in project.get("sketches", []) if item["sketch_id"] == sketch.get("sketch_id")), None)
    if (target is None or not isinstance(sketch.get("created_at"), str) or not sketch["created_at"]
            or target.get("created_at") != sketch["created_at"]):
        raise GeometryFailure("invalid_section_target: target sketch requires its current creation identity")
    datum = datums.get((sketch.get("datum_definition_id"), sketch.get("datum_id")))
    if datum and datum.get("topology_source"):
        raise GeometryFailure("unsupported_section_datum: target requires an independent plane Datum")
    try:
        _root_contract(project, sketch, source, curve_type=curve_type)
        frame = _target_frame(project, sketch, root_shape, datums, step_sources)
        axes = _frame_axes(frame)
    except GeometryFailure as error:
        message = str(error)
        if error.feature_id:
            message = message.removeprefix(f"{error.feature_id}: ")
        raise GeometryFailure(message.replace("projection", "section"), error.feature_id) from error
    return frame, axes


def _source_cylinder(root_shape, source):
    from .cad import GeometryFailure

    fid = source["source_feature_id"]
    if root_shape is None:
        raise GeometryFailure("unresolved_section_source: native root shape is not ready", fid)
    status, face = topology.resolve(root_shape, "face", source["source_face_key"])
    if status != "unique":
        raise GeometryFailure(f"{status}_section_source: side Face cannot be uniquely recovered", fid)
    descriptor = topology.describe(root_shape, face)
    if descriptor["source_keys"] != [source["source_face_key"]]:
        raise GeometryFailure("ambiguous_section_source: side Face must have one native author identity", fid)
    faces = root_shape.Faces()
    cylinders = [item for item in faces if item.geomType() == "CYLINDER"]
    if (not root_shape.isValid() or len(root_shape.Solids()) != 1 or len(faces) != 3
            or len(cylinders) != 1 or not cylinders[0].isSame(face)
            or any(item.geomType() != "PLANE" for item in faces if not item.isSame(face))):
        raise GeometryFailure("unsupported_section_source: expected the complete native single-cylinder root", fid)
    surface = BRepAdaptor_Surface(face.wrapped)
    cylinder = surface.Cylinder()
    location, axis = cylinder.Location().Coord(), cylinder.Axis().Direction().Coord()
    radius = cylinder.Radius()
    first_u, last_u = surface.FirstUParameter(), surface.LastUParameter()
    first_v, last_v = surface.FirstVParameter(), surface.LastVParameter()
    if (not all(math.isfinite(value) for value in (*location, *axis, radius, first_u, last_u, first_v, last_v))
            or radius <= 1e-9 or radius > 10000 or last_v - first_v <= 2e-9
            or abs(last_u - first_u - math.tau) > 1e-12):
        raise GeometryFailure("invalid_section_source: actual cylinder support is incomplete or degenerate", fid)
    return face, location, axis, radius, (first_v, last_v)


def _provenance(operation, root_shape, shape, edge, face, source):
    from .cad import GeometryFailure

    generated_parents, modified_parents, records = [], [], []
    outputs = shape.Edges() + shape.Vertices()
    # Include untracked seams: omitting their builder history could fabricate uniqueness.
    for member in root_shape.Faces() + root_shape.Edges():
        relations = {}
        for relation in ("Generated", "Modified"):
            descendants = [cq.Shape.cast(item) for item in topology._history_shapes(getattr(operation, relation)(member.wrapped))]
            relations[relation.lower()] = [
                {"shape_type": item.ShapeType(), "is_actual_section_edge": item.isSame(edge),
                 "is_actual_section_member": any(item.isSame(output) for output in outputs)}
                for item in descendants]
            if any(item.isSame(edge) for item in descendants):
                (generated_parents if relation == "Generated" else modified_parents).append(member)
        records.append({"parent_shape_type": member.ShapeType(), "parent_geometry_type": member.geomType(),
                        "parent_source": topology.describe(root_shape, member), **relations})
    ancestor = TopoDS_Face()
    found = operation.HasAncestorFaceOn1(edge.wrapped, ancestor)
    if (len(generated_parents) != 1 or not generated_parents[0].isSame(face) or modified_parents
            or not found or ancestor.IsNull() or not ancestor.IsSame(face.wrapped)
            or not any(ancestor.IsSame(item.wrapped) for item in root_shape.Faces())):
        raise GeometryFailure("ambiguous_section_provenance: actual Section Edge requires one generated native side Face and the same root ancestor",
                              source["source_feature_id"])
    plane_ancestor = TopoDS_Face()
    plane_found = operation.HasAncestorFaceOn2(edge.wrapped, plane_ancestor)
    return {"is_done": operation.IsDone(), "edge_count": len(shape.Edges()), "vertex_count": len(shape.Vertices()),
            "generated": records, "ancestor_on1": found, "ancestor_on1_matches_fixed_source_face": True,
            "source_face": topology.describe(root_shape, face),
            # A gp_Pln operand may have an internal ancestor Face; it has no authored Face key.
            "ancestor_on2_for_gp_plane": plane_found, "plane_author_identity": "definition_and_datum_id"}


def section_component_key(sketch, source, operation_id, *, curve_type="circle"):
    return topology.source_key("section", operation_id, curve_type, source["definition_id"], source["source_feature_id"],
                               source["source_feature_created_at"], source["source_face_key"], "effective_sketch_plane",
                               sketch["datum_definition_id"], sketch["datum_id"], sketch["sketch_id"], sketch["created_at"])


def resolve_circle_section(project, sketch, source, root_shape, datums, step_sources, *, operation_id):
    """Return the actual new Section Edge, UV Circle support and audited author lineage."""
    from .cad import GeometryFailure

    if not isinstance(operation_id, str) or not operation_id:
        raise GeometryFailure("invalid_section_operation: an explicit operation identity is required")
    frame, (origin, x, y, normal) = _context(project, sketch, source, root_shape, datums, step_sources)
    face, location, axis, radius, limits = _source_cylinder(root_shape, source)
    try:
        operation = BRepAlgoAPI_Section(root_shape.wrapped, gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)), False)
        operation.Build()
        if not operation.IsDone():
            raise GeometryFailure("section_build_failure: native Section builder did not finish", source["source_feature_id"])
        shape = cq.Shape.cast(operation.Shape())
        cross = cq.Vector(*axis).cross(cq.Vector(*normal)).Length
        if cross > 1e-12:
            raise GeometryFailure("unsupported_section_plane: target normal must be parallel or antiparallel to the actual cylinder axis")
        alignment = math.fsum(a * b for a, b in zip(axis, normal))
        parameter = math.fsum((a - b) * n for a, b, n in zip(origin, location, normal)) / alignment
        if not limits[0] + 1e-9 < parameter < limits[1] - 1e-9:
            raise GeometryFailure("unsupported_section_plane: plane must cut strictly inside the actual cylinder side interval")
        edges = shape.Edges()
        vertices = shape.Vertices()
        edge_vertices = edges[0].Vertices() if len(edges) == 1 else []
        if (not shape.isValid() or len(edges) != 1 or len(vertices) != 1 or shape.Faces() or shape.Solids()
                or len(edge_vertices) != 1 or not vertices[0].isSame(edge_vertices[0])):
            raise GeometryFailure("invalid_section_curve: actual Section must contain exactly one valid complete Circle")
        edge = edges[0]
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        if (edge.geomType() != "CIRCLE" or not edge.IsClosed() or len(edge.Vertices()) != 1
                or not all(math.isfinite(value) for value in (first, last)) or abs(last - first - math.tau) > 1e-12
                or any(edge.isSame(item) for item in root_shape.Edges())):
            raise GeometryFailure("invalid_section_curve: actual Section must be one new full-period Circle with no semantic endpoints")
        circle = curve.Circle()
        center, actual_axis = circle.Location().Coord(), circle.Axis().Direction().Coord()
        actual_radius = circle.Radius()
        expected_center = [base + parameter * direction for base, direction in zip(location, axis)]
        center_error, radius_error = math.dist(center, expected_center), abs(actual_radius - radius)
        period_error = abs(last - first - math.tau) * actual_radius
        plane_distance = abs(math.fsum((a - b) * n for a, b, n in zip(center, origin, normal)))
        axis_error = cq.Vector(*actual_axis).cross(cq.Vector(*normal)).Length * actual_radius
        if (not all(math.isfinite(value) for value in (*center, *actual_axis, actual_radius, center_error, radius_error,
                                                     period_error, plane_distance, axis_error))
                or actual_radius <= 1e-9 or max(center_error, radius_error, period_error, plane_distance + axis_error) > 1e-9):
            raise GeometryFailure("invalid_section_precision: actual Circle support exceeds 1e-9 mm from the native cylinder-plane intersection")
        center_uv = _project_uv([center], frame)[0]
        reconstructed_center = [base + center_uv[0] * a + center_uv[1] * b for base, a, b in zip(origin, x, y)]
        if math.dist(center, reconstructed_center) > 1e-9:
            raise GeometryFailure("invalid_section_precision: target UV frame cannot preserve the actual Circle center within 1e-9 mm")
        provenance = _provenance(operation, root_shape, shape, edge, face, source)
    except GeometryFailure:
        raise
    except Exception as error:
        if isinstance(error, (ValueError, RuntimeError)) or type(error).__module__.startswith("OCP"):
            raise GeometryFailure(f"section_build_failure: {type(error).__name__}: {error}", source["source_feature_id"]) from error
        raise
    key = section_component_key(sketch, source, operation_id)
    topology.attach(shape, {edge: ({key}, False)})
    provenance.update(design_version=project["current_version"], actual_circle={"center_mm": list(center), "radius_mm": actual_radius,
                      "axis": list(actual_axis), "trim_parameters": [first, last]},
                      cylinder_v_parameters=list(limits), plane_axis_parameter=parameter,
                      precision_errors_mm={"center": center_error, "radius": radius_error, "period": period_error,
                                           "plane_support": plane_distance + axis_error})
    return {"shape": shape, "edge": edge, "source": {**{field: source[field] for field in
            ("definition_id", "source_feature_id", "source_feature_created_at", "source_face_key")},
            "component_source_key": key, "endpoint_source_keys": []},
            "geometry": {"type": "circle", "center": center_uv, "radius": actual_radius},
            "plane_frame": frame, "provenance": provenance}


def resolve_ellipse_section(project, sketch, source, root_shape, datums, step_sources, *, operation_id):
    """Return an actual complete oblique cylinder-plane ELLIPSE Section and its UV authority."""
    from .cad import GeometryFailure

    if not isinstance(operation_id, str) or not operation_id:
        raise GeometryFailure("invalid_section_operation: an explicit operation identity is required")
    frame, (origin, x, y, normal) = _context(project, sketch, source, root_shape, datums, step_sources,
                                             curve_type="ellipse")
    face, location, axis, radius, limits = _source_cylinder(root_shape, source)
    try:
        operation = BRepAlgoAPI_Section(root_shape.wrapped, gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)), False)
        operation.Build()
        if not operation.IsDone():
            raise GeometryFailure("section_build_failure: native Section builder did not finish", source["source_feature_id"])
        shape = cq.Shape.cast(operation.Shape())
        cross = cq.Vector(*axis).cross(cq.Vector(*normal)).Length
        if cross <= 1e-12:
            raise GeometryFailure("invalid_section_curve: an elliptic Section requires a nonparallel cylinder and plane")
        alignment = math.fsum(a * b for a, b in zip(axis, normal))
        parameter = math.fsum((a - b) * n for a, b, n in zip(origin, location, normal)) / alignment
        if not limits[0] + 1e-9 < parameter < limits[1] - 1e-9:
            raise GeometryFailure(f"unsupported_section_plane: plane must cut strictly inside the actual cylinder side interval: location={location}, axis={axis}, radius={radius}, limits={limits}, origin={origin}, alignment={alignment}, parameter={parameter}")
        edges, vertices = shape.Edges(), shape.Vertices()
        edge_vertices = edges[0].Vertices() if len(edges) == 1 else []
        if (not shape.isValid() or len(edges) != 1 or len(vertices) != 1 or shape.Faces() or shape.Solids()
                or len(edge_vertices) != 1 or not vertices[0].isSame(edge_vertices[0])):
            raise GeometryFailure("invalid_section_curve: actual Section must contain exactly one valid complete Ellipse")
        edge = edges[0]
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        if (edge.geomType() != "ELLIPSE" or not edge.IsClosed() or len(edge.Vertices()) != 1
                or not all(math.isfinite(value) for value in (first, last)) or abs(last - first - math.tau) > 1e-12
                or any(edge.isSame(item) for item in root_shape.Edges())):
            raise GeometryFailure("invalid_section_curve: actual Section must be one new full-period Ellipse with no semantic endpoints")
        ellipse = curve.Ellipse()
        center = ellipse.Location().Coord()
        actual_axis = ellipse.XAxis().Direction().Coord()
        major, minor = ellipse.MajorRadius(), ellipse.MinorRadius()
        expected_center = [base + parameter * direction for base, direction in zip(location, axis)]
        center_error = math.dist(center, expected_center)
        plane_distance = abs(math.fsum((value - base) * direction for value, base, direction in zip(center, origin, normal)))
        axis_error = abs(cq.Vector(*actual_axis).cross(cq.Vector(*normal)).Length - 1)
        major_error = abs(major - radius / abs(alignment))
        minor_error, radius_error = abs(minor - radius), abs(major - minor)
        if (not all(math.isfinite(value) for value in (*center, *actual_axis, major, minor, center_error, major_error,
                                                     minor_error, plane_distance, axis_error))
                or minor <= 1e-9 or radius_error <= 1e-9
                or max(center_error, major_error, minor_error, plane_distance, axis_error) > 1e-9):
            raise GeometryFailure("invalid_section_precision: actual Ellipse support exceeds 1e-9 mm from the native cylinder-plane intersection")
        center_uv = _project_uv([center], frame)[0]
        reconstructed = [base + center_uv[0] * a + center_uv[1] * b for base, a, b in zip(origin, x, y)]
        if math.dist(center, reconstructed) > 1e-9:
            raise GeometryFailure("invalid_section_precision: target UV frame cannot preserve the actual Ellipse center within 1e-9 mm")
        direction_uv = _project_uv([[base + offset for base, offset in zip(center, actual_axis)]], frame)[0]
        major_vector = [value - base for value, base in zip(direction_uv, center_uv)]
        magnitude = math.hypot(*major_vector)
        if not 1 - 1e-9 < magnitude < 1 + 1e-9:
            raise GeometryFailure("invalid_section_precision: target UV frame cannot preserve the native major axis")
        rotation = math.degrees(math.atan2(major_vector[1], major_vector[0])) % 180
        u, v = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
        implicit_errors = []
        for fraction in (0, 0.125, 0.25, 0.5, 0.75, 0.875, 1):
            point = curve.Value(first + fraction * (last - first))
            uv = _project_uv([[point.X(), point.Y(), point.Z()]], frame)[0]
            dx, dy = uv[0] - center_uv[0], uv[1] - center_uv[1]
            implicit_errors.append(abs((dx * u + dy * v) ** 2 / major ** 2 + (-dx * v + dy * u) ** 2 / minor ** 2 - 1))
        if max(implicit_errors) > 1e-9:
            raise GeometryFailure("invalid_section_precision: actual Ellipse trim does not match its native UV parameters")
        provenance = _provenance(operation, root_shape, shape, edge, face, source)
    except GeometryFailure:
        raise
    except Exception as error:
        if isinstance(error, (ValueError, RuntimeError)) or type(error).__module__.startswith("OCP"):
            raise GeometryFailure(f"section_build_failure: {type(error).__name__}: {error}", source["source_feature_id"]) from error
        raise
    key = section_component_key(sketch, source, operation_id, curve_type="ellipse")
    topology.attach(shape, {edge: ({key}, False)})
    provenance.update(design_version=project["current_version"], actual_ellipse={"center_mm": list(center), "major_radius_mm": major,
                      "minor_radius_mm": minor, "axis": list(actual_axis), "trim_parameters": [first, last]},
                      cylinder_v_parameters=list(limits), plane_axis_parameter=parameter,
                      precision_errors_mm={"center": center_error, "major": major_error, "minor": minor_error,
                                           "plane_support": plane_distance + axis_error, "uv_implicit": max(implicit_errors)})
    return {"shape": shape, "edge": edge, "source": {**{field: source[field] for field in
            ("definition_id", "source_feature_id", "source_feature_created_at", "source_face_key")},
            "curve_type": "ellipse", "component_source_key": key, "endpoint_source_keys": []},
            "geometry": {"type": "ellipse", "center": center_uv, "major_radius": major, "minor_radius": minor,
                         "rotation_degrees": rotation}, "plane_frame": frame, "provenance": provenance}


def _line_loop_key(sketch, source, operation_id, member_type, parent_key):
    return topology.source_key("section", operation_id, "line_loop", source["definition_id"],
                               source["source_feature_id"], source["source_feature_created_at"], "effective_sketch_plane",
                               sketch["datum_definition_id"], sketch["datum_id"], sketch["sketch_id"], sketch["created_at"],
                               member_type, parent_key)


def _line_source_faces(project, source, root_shape):
    from .cad import GeometryFailure

    fid = source["source_feature_id"]
    if root_shape is None:
        raise GeometryFailure("unresolved_section_source: native root shape is not ready", fid)
    feature = next(item for item in project["features"] if item["feature_id"] == fid)
    profile = next(item for item in project["sketches"] if item["sketch_id"] == feature["parameters"]["sketch_id"])
    expected = {topology.source_key("prism", fid, profile["sketch_id"], [feature["created_at"], profile["created_at"]],
                                    "entity", item["entity_id"], "side") for item in profile["entities"]}
    if set(source["source_face_keys"]) != expected:
        raise GeometryFailure("invalid_section_source: fixed Face keys must identify all four current native authored sides", fid)
    faces = {}
    for key in sorted(expected):
        status, face = topology.resolve(root_shape, "face", key)
        if status != "unique":
            raise GeometryFailure(f"{status}_section_source: each fixed side Face must recover uniquely", fid)
        if topology.describe(root_shape, face)["source_keys"] != [key]:
            raise GeometryFailure("ambiguous_section_source: each side Face requires one native author identity", fid)
        faces[key] = face
    if (not root_shape.isValid() or len(root_shape.Solids()) != 1 or len(root_shape.Faces()) != 6
            or len(root_shape.Edges()) != 12 or len(root_shape.Vertices()) != 8
            or any(item.geomType() != "PLANE" for item in root_shape.Faces())
            or any(item.geomType() != "LINE" for item in root_shape.Edges())):
        raise GeometryFailure("unsupported_section_source: expected the complete native four-LINE extrusion root", fid)
    return faces


def _line_loop_history(operation, root_shape, shape):
    edges, vertices = shape.Edges(), shape.Vertices()
    outputs = edges + vertices
    generated, modified, records = [[] for _ in outputs], [[] for _ in outputs], []
    # Scan all parent dimensions, including untracked vertices and edges.
    for parent in root_shape.Faces() + root_shape.Edges() + root_shape.Vertices():
        record = {"parent_shape_type": parent.ShapeType(), "parent_geometry_type": parent.geomType(),
                  "parent_source": topology.describe(root_shape, parent)}
        for name, contributors in (("Generated", generated), ("Modified", modified)):
            descendants = [cq.Shape.cast(item) for item in topology._history_shapes(getattr(operation, name)(parent.wrapped))]
            rows = []
            for item in descendants:
                matches = [index for index, output in enumerate(outputs) if item.isSame(output)]
                rows.append({"shape_type": item.ShapeType(),
                             "section_edge_index": next((index for index in matches if index < len(edges)), None),
                             "section_vertex_index": next((index - len(edges) for index in matches if index >= len(edges)), None),
                             "is_actual_section_member": bool(matches)})
            for index, output in enumerate(outputs):
                if any(item.isSame(output) for item in descendants):
                    contributors[index].append(parent)
            record[name.lower()] = rows
        records.append(record)
    return generated, modified, records


def _line_axial_intersections(root_shape, faces, origin, normal, feature_id):
    """Actual common side boundaries prove axial roles before plane arithmetic."""
    from .cad import GeometryFailure

    axials = {}
    for edge in root_shape.Edges():
        sides = [key for key, face in faces.items() if any(edge.isSame(member) for member in face.Edges())]
        if len(sides) > 2:
            raise GeometryFailure("ambiguous_section_endpoint: an axial boundary requires exactly two distinct fixed side Faces", feature_id)
        if len(sides) != 2:
            continue
        descriptor = topology.describe(root_shape, edge)
        if descriptor["source_status"] != "unique" or len(descriptor["source_keys"]) != 1:
            raise GeometryFailure("ambiguous_section_endpoint: each actual axial parent requires one unique native author identity", feature_id)
        key = descriptor["source_keys"][0]
        if key in axials:
            raise GeometryFailure("ambiguous_section_endpoint: four actual axial boundaries require distinct native author identities", feature_id)
        axials[key] = {"edge": edge, "side_face_keys": sorted(sides)}
    if len(axials) != 4:
        raise GeometryFailure("ambiguous_section_endpoint: four fixed side Faces require exactly four actual common axial boundaries", feature_id)
    for axial in axials.values():
        edge = axial["edge"]
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        if edge.geomType() != "LINE" or not all(math.isfinite(value) for value in (first, last)) or last - first <= 2e-9:
            raise GeometryFailure("invalid_section_endpoint: actual axial parent must be one finite LINE", feature_id)
        location, direction = curve.Line().Location().Coord(), curve.Line().Direction().Coord()
        alignment = math.fsum(a * b for a, b in zip(direction, normal))
        if not math.isfinite(alignment) or abs(alignment) <= 1e-12:
            raise GeometryFailure("unsupported_section_plane: plane must stably cross every actual axial Edge", feature_id)
        parameter = math.fsum((a - b) * n for a, b, n in zip(origin, location, normal)) / alignment
        point = [base + parameter * axis for base, axis in zip(location, direction)]
        if (not all(math.isfinite(value) for value in (*point, parameter))
                or not first + 1e-9 < parameter < last - 1e-9):
            raise GeometryFailure("unsupported_section_plane: plane must cut strictly inside every actual axial Edge interval", feature_id)
        axial.update(interval=[first, last], parameter=parameter, point=point, alignment=alignment)
    return axials


def resolve_line_section_loop(project, sketch, source, root_shape, datums, step_sources, *, operation_id):
    """Resolve an internal four-LINE loop from actual history and shared new Vertices.

    This grants no serialized Sketch/solver authority and is not a public Section request.
    """
    from .cad import GeometryFailure

    if not isinstance(operation_id, str) or not operation_id:
        raise GeometryFailure("invalid_section_operation: an explicit operation identity is required")
    keys = source.get("source_face_keys") if isinstance(source, dict) else None
    if (not isinstance(keys, list) or len(keys) != 4
            or any(not isinstance(key, str) or not key for key in keys) or len(set(keys)) != 4):
        raise GeometryFailure("invalid_section_source: four distinct fixed native side Face identities are required")
    frame, (origin, x, y, normal) = _context(project, sketch, source, root_shape, datums, step_sources, curve_type="line")
    faces = _line_source_faces(project, source, root_shape)
    fid = source["source_feature_id"]
    try:
        axials = _line_axial_intersections(root_shape, faces, origin, normal, fid)
        operation = BRepAlgoAPI_Section(root_shape.wrapped, gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)), False)
        operation.Build()
        if not operation.IsDone():
            raise GeometryFailure("section_build_failure: native Section builder did not finish", fid)
        shape = cq.Shape.cast(operation.Shape())
        edges, vertices = shape.Edges(), shape.Vertices()
        if (not shape.isValid() or len(edges) != 4 or len(vertices) != 4 or shape.Faces() or shape.Solids()
                or any(edge.isSame(parent) for edge in edges for parent in root_shape.Edges())
                or any(vertex.isSame(parent) for vertex in vertices for parent in root_shape.Vertices())):
            raise GeometryFailure("invalid_section_curve: Section requires four new LINE Edges and four new shared Vertices", fid)
        generated, modified, history = _line_loop_history(operation, root_shape, shape)
        endpoints, endpoint_parents, endpoint_incidence, errors = [], {}, {}, []
        for index, vertex in enumerate(vertices):
            parents = generated[len(edges) + index]
            if len(parents) != 1 or modified[len(edges) + index] or parents[0].ShapeType() != "Edge":
                raise GeometryFailure("ambiguous_section_endpoint: each new Vertex requires one Generated native axial Edge", fid)
            parent = parents[0]
            descriptor = topology.describe(root_shape, parent)
            if descriptor["source_status"] != "unique" or len(descriptor["source_keys"]) != 1:
                raise GeometryFailure("ambiguous_section_endpoint: each actual axial parent requires one unique native author identity", fid)
            parent_key = descriptor["source_keys"][0]
            axial = axials.get(parent_key)
            if axial is None or not parent.isSame(axial["edge"]):
                raise GeometryFailure("ambiguous_section_endpoint: Generated parent must be an actual common boundary of two fixed side Faces", fid)
            point = vertex.Center().toTuple()
            error = math.dist(point, axial["point"])
            if not math.isfinite(error) or error > 1e-9:
                raise GeometryFailure("invalid_section_precision: new Vertex exceeds 1e-9 mm from its axial Edge-plane intersection", fid)
            key = _line_loop_key(sketch, source, operation_id, "vertex", parent_key)
            adjacent = [i for i, edge in enumerate(edges) if any(vertex.isSame(member) for member in edge.Vertices())]
            if len(adjacent) != 2 or key in endpoint_parents:
                raise GeometryFailure("ambiguous_section_endpoint: four unique axial sources must each name one actual Vertex shared by two Edges", fid)
            endpoint_parents[key] = parent
            endpoint_incidence[key] = adjacent
            endpoints.append({"vertex": vertex, "source": {"endpoint_source_key": key, "source_axial_edge_key": parent_key},
                              "point": _project_uv([point], frame)[0], "axis_interval": axial["interval"],
                              "axis_parameter": axial["parameter"], "precision_error_mm": error})
            errors.append(error)
        by_vertex = {item["vertex"]: item for item in endpoints}
        components, used_faces = [], set()
        for index, edge in enumerate(edges):
            parents = generated[index]
            if len(parents) != 1 or modified[index] or parents[0].ShapeType() != "Face":
                raise GeometryFailure("ambiguous_section_provenance: each new LINE requires one Generated native side Face", fid)
            face = parents[0]
            matched = [key for key, member in faces.items() if face.isSame(member)]
            ancestor = TopoDS_Face()
            if (len(matched) != 1 or matched[0] in used_faces
                    or not operation.HasAncestorFaceOn1(edge.wrapped, ancestor) or ancestor.IsNull()
                    or not ancestor.IsSame(face.wrapped)):
                raise GeometryFailure("ambiguous_section_provenance: generated side Faces must equal the four fixed sources with the same root ancestor", fid)
            used_faces.add(matched[0])
            curve = BRepAdaptor_Curve(edge.wrapped)
            first, last = curve.FirstParameter(), curve.LastParameter()
            members = edge.Vertices()
            if (edge.geomType() != "LINE" or edge.IsClosed() or len(members) != 2
                    or not all(math.isfinite(value) for value in (first, last)) or last - first <= 1e-9
                    or any(member not in by_vertex for member in members) or members[0].isSame(members[1])):
                raise GeometryFailure("invalid_section_curve: each component must be one finite LINE with two actual shared endpoints", fid)
            ordered = sorted((by_vertex[member] for member in members), key=lambda item: item["source"]["endpoint_source_key"])
            points = [item["vertex"].Center().toTuple() for item in ordered]
            actual = [curve.Value(value).Coord() for value in (first, last)]
            trim_error = min(max(math.dist(a, b) for a, b in zip(actual, order)) for order in (points, list(reversed(points))))
            surface = BRepAdaptor_Surface(face.wrapped).Plane()
            face_origin, face_normal = surface.Location().Coord(), surface.Axis().Direction().Coord()
            for item, point in zip(ordered, points):
                parent = endpoint_parents[item["source"]["endpoint_source_key"]]
                if not any(parent.isSame(member) for member in face.Edges()):
                    raise GeometryFailure("ambiguous_section_endpoint: each Generated axial parent must be an actual boundary of its side Face", fid)
                uv = item["point"]
                rebuilt = [base + uv[0] * a + uv[1] * b for base, a, b in zip(origin, x, y)]
                errors.extend((math.dist(point, rebuilt), abs(math.fsum((a - b) * n for a, b, n in zip(point, face_origin, face_normal)))))
            errors.append(trim_error)
            if not all(math.isfinite(value) and value <= 1e-9 for value in errors) or math.dist(*[item["point"] for item in ordered]) <= 1e-9:
                raise GeometryFailure("invalid_section_precision: finite LINE and shared UV support must agree within 1e-9 mm", fid)
            plane_ancestor = TopoDS_Face()
            components.append({"edge": edge, "source": {"source_face_key": matched[0],
                               "component_source_key": _line_loop_key(sketch, source, operation_id, "edge", matched[0]),
                               "endpoint_source_keys": [item["source"]["endpoint_source_key"] for item in ordered]},
                               "geometry": {"type": "line", "start": ordered[0]["point"], "end": ordered[1]["point"]},
                               "ancestor_on1_matches_fixed_source_face": True,
                               "ancestor_on2_for_gp_plane": operation.HasAncestorFaceOn2(edge.wrapped, plane_ancestor)})
        for endpoint in endpoints:
            adjacent = endpoint_incidence[endpoint["source"]["endpoint_source_key"]]
            actual_sides = sorted(components[index]["source"]["source_face_key"] for index in adjacent)
            if actual_sides != axials[endpoint["source"]["source_axial_edge_key"]]["side_face_keys"]:
                raise GeometryFailure("ambiguous_section_endpoint: shared Vertex sides must match its actual axial boundary parents", fid)
        graph = {key: set() for key in endpoint_parents}
        for item in components:
            a, b = item["source"]["endpoint_source_keys"]
            graph[a].add(b)
            graph[b].add(a)
        pending, seen = [next(iter(graph))], set()
        while pending:
            key = pending.pop()
            if key not in seen:
                seen.add(key)
                pending.extend(graph[key] - seen)
        if len(seen) != 4 or any(len(neighbours) != 2 for neighbours in graph.values()):
            raise GeometryFailure("invalid_section_curve: four components must form one connected closed loop", fid)
        wire = cq.Wire.assembleEdges(edges)
        if (not wire.isValid() or not wire.IsClosed() or len(wire.Edges()) != 4 or len(wire.Vertices()) != 4
                or any(not any(member.isSame(edge) for edge in edges) for member in wire.Edges())
                or any(not any(member.isSame(vertex) for vertex in vertices) for member in wire.Vertices())):
            raise GeometryFailure("invalid_section_curve: closed wire must retain the actual Section members", fid)
    except GeometryFailure as error:
        if "projection" in str(error):
            message = str(error).removeprefix(f"{error.feature_id}: ") if error.feature_id else str(error)
            raise GeometryFailure(message.replace("projection", "section"), error.feature_id) from error
        raise
    except Exception as error:
        if isinstance(error, (ValueError, RuntimeError)) or type(error).__module__.startswith("OCP"):
            raise GeometryFailure(f"section_build_failure: {type(error).__name__}: {error}", fid) from error
        raise
    topology.attach(shape, {**{item["edge"]: ({item["source"]["component_source_key"]}, False) for item in components},
                            **{item["vertex"]: ({item["source"]["endpoint_source_key"]}, False) for item in endpoints}})
    return {"shape": shape, "wire": wire, "source": {**{field: source[field] for field in
            ("definition_id", "source_feature_id", "source_feature_created_at")}, "source_face_keys": sorted(keys), "operation_id": operation_id},
            "components": sorted(components, key=lambda item: item["source"]["source_face_key"]),
            "endpoints": sorted(endpoints, key=lambda item: item["source"]["endpoint_source_key"]), "plane_frame": frame,
            "provenance": {"is_done": True, "design_version": project["current_version"], "edge_count": len(edges),
                           "vertex_count": len(vertices), "generated": history, "all_members_new": True,
                           "axial_parent_roles": [{"source_axial_edge_key": key, **{field: item[field] for field in
                               ("side_face_keys", "interval", "parameter", "point", "alignment")}} for key, item in sorted(axials.items())],
                           "shared_vertex_incidence": endpoint_incidence, "closed_wire_retains_actual_members": True,
                           "max_precision_error_mm": max(errors)}}
