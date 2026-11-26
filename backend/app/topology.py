"""Keep proven OCCT construction history separate from revision-local fingerprints."""

from collections import Counter
from hashlib import sha256
import importlib
import json
import math
from types import SimpleNamespace

import cadquery as cq
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Curve2d, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire, BRepBuilderAPI_NurbsConvert, BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform, BRepBuilderAPI_TransitionMode
from OCP.BRepGProp import BRepGProp
from OCP.BRepLib import BRepLib
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepOffset import BRepOffset_MakeOffset
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape, BRepOffsetAPI_MakePipeShell, BRepOffsetAPI_MakeThickSolid, BRepOffsetAPI_ThruSections
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol
from OCP.BRepTools import BRepTools_ReShape, BRepTools_WireExplorer
from OCP.ElCLib import ElCLib
from OCP.GeomAbs import GeomAbs_Arc, GeomAbs_Ellipse
from OCP.Geom2d import Geom2d_BSplineCurve, Geom2d_Circle, Geom2d_Ellipse, Geom2d_Line
from OCP.GeomConvert import GeomConvert
from OCP.GProp import GProp_GProps
from OCP.ShapeBuild import ShapeBuild_ReShape
from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
from OCP.ShapeFix import ShapeFix_Edge, ShapeFix_Face, ShapeFix_Shape
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_FORWARD, TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX
from OCP.TopExp import TopExp
from OCP.TopLoc import TopLoc_Location
from OCP.TColgp import TColgp_Array1OfPnt2d
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.TopoDS import TopoDS, TopoDS_Wire
from OCP.TopTools import TopTools_DataMapOfShapeShape, TopTools_HSequenceOfShape, TopTools_ListOfShape, TopTools_IndexedMapOfShape
from OCP.gp import gp_Ax1, gp_Ax2, gp_Ax22d, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d, gp_Trsf


try:
    _native_offset_history = importlib.import_module("app._native_topology_history")
except ModuleNotFoundError as exc:
    if exc.name != "app._native_topology_history":
        raise
    _native_offset_history = None
else:
    if _native_offset_history.protocol_version != 1 or _native_offset_history.occt_version != "7.9.3":
        raise RuntimeError("native topology history version mismatch; rebuild the fixed OCCT module")


class NativePropertiesError(ValueError):
    pass


def volume_properties(shape):
    # Fixed Gauss rules mismeasure rational curves; populate volume, centroid and inertia together.
    try:
        properties = GProp_GProps()
        error = BRepGProp.VolumePropertiesGK_s(shape.wrapped, properties, 1e-12, False, True, True, True, False)
        matrix = properties.MatrixOfInertia()
        values = (properties.Mass(), *properties.CentreOfMass().Coord(),
                  *(matrix.Value(row, column) for row in range(1, 4) for column in range(1, 4)))
    except Exception as exc:
        raise NativePropertiesError("native volume properties failed") from exc
    if not math.isfinite(error) or error < 0 or any(not math.isfinite(value) for value in values):
        raise NativePropertiesError("native volume properties failed")
    return properties


def volume(shape):
    try:
        properties = GProp_GProps()
        error = BRepGProp.VolumePropertiesGK_s(shape.wrapped, properties, 1e-12, False, True, False, False, False)
        mass = properties.Mass()
    except Exception as exc:
        raise NativePropertiesError("native volume properties failed") from exc
    if not math.isfinite(error) or error < 0 or not math.isfinite(mass):
        raise NativePropertiesError("native volume properties failed")
    return mass


def surface_properties(shape):
    try:
        properties = GProp_GProps()
        error = BRepGProp.SurfaceProperties_s(shape.wrapped, properties, 1e-12, False)
        matrix = properties.MatrixOfInertia()
        values = (properties.Mass(), *properties.CentreOfMass().Coord(),
                  *(matrix.Value(row, column) for row in range(1, 4) for column in range(1, 4)))
    except Exception as exc:
        raise NativePropertiesError("native surface properties failed") from exc
    if not math.isfinite(error) or error < 0 or any(not math.isfinite(value) for value in values):
        raise NativePropertiesError("native surface properties failed")
    return properties


def area(shape):
    return surface_properties(shape).Mass()


def source_key(*origin) -> str:
    return "topo_" + sha256(json.dumps(origin, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def entries(shape):
    return getattr(shape, "_topology_sources", {})


def _members(shape):
    return shape.Faces() + shape.Edges() + shape.Vertices()


def _history_shapes(shapes):
    # OCP's iterator termination is costly; consume the known length without mutating builder history.
    iterator = iter(shapes)
    for _ in range(len(shapes)):
        yield next(iterator)


def attach(shape, sources):
    members = set(_members(shape))
    sources = {item: (frozenset(keys), uncertain) for item, (keys, uncertain) in sources.items()
               if item in members and keys}
    counts = Counter(key for keys, _ in sources.values() for key in keys)
    shape._topology_sources = {
        item: (keys, uncertain or len(keys) != 1 or any(counts[key] != 1 for key in keys))
        for item, (keys, uncertain) in sources.items()
    }
    return shape


def describe(shape, item):
    keys, uncertain = entries(shape).get(item, (frozenset(), False))
    return {"source_keys": sorted(keys),
            "source_status": "untracked" if not keys else "ambiguous" if uncertain else "unique"}


def resolve(shape, kind, key):
    members = {"face": shape.Faces, "edge": shape.Edges, "vertex": shape.Vertices}[kind]()
    candidates = [item for item in members
                  if key in entries(shape).get(item, ((), False))[0]]
    if not candidates:
        return "missing", None
    if len(candidates) != 1 or describe(shape, candidates[0])["source_status"] != "unique":
        return "ambiguous", None
    return "unique", candidates[0]


def history(shape, inputs, operation, feature_id=None):
    """Only IsSame or the builder's Modified/Generated relation can transfer identity."""
    if not any(entries(item) for item in inputs):
        return shape
    members = set(_members(shape))
    output = {}
    contributors = {}
    native_offset = None
    if feature_id and _native_offset_history is not None:
        if isinstance(operation, BRepOffsetAPI_MakeOffsetShape):
            candidate = operation.MakeOffset()
        elif isinstance(operation, BRepOffset_MakeOffset):
            candidate = operation
        else:
            candidate = None
        # Simple offsets can leave a previous Join builder in the API wrapper.
        if candidate is not None and candidate.IsDone() and candidate.Shape().IsSame(shape.wrapped):
            native_offset = candidate

    def add(item, keys, uncertain, original):
        if item in members:
            contributors.setdefault(item, set()).add(original)
            previous, was_uncertain = output.get(item, (frozenset(), False))
            output[item] = (previous | frozenset(keys), was_uncertain or uncertain or len(contributors[item]) > 1)

    for original in inputs:
        vertex_faces = Counter(vertex for face in original.Faces() for vertex in face.Vertices()) if feature_id else {}
        for item in _members(original):
            keys, uncertain = entries(original).get(item, (frozenset(), True))
            add(item, keys, uncertain, item)
            for modified in _history_shapes(operation.Modified(item.wrapped)):
                target = cq.Shape.cast(modified)
                if target.ShapeType() == item.ShapeType():
                    add(target, keys, uncertain, item)
            if feature_id:
                complete_vertex_history = native_offset is not None and item.ShapeType() == "Vertex"
                if complete_vertex_history:
                    generated_shapes = _native_offset_history.generated(native_offset, item.wrapped)
                else:
                    generated_shapes = operation.Generated(item.wrapped)
                for generated in _history_shapes(generated_shapes):
                    target = cq.Shape.cast(generated)
                    if target in members:
                        generated_keys = [source_key("generated", feature_id, target.ShapeType(), sorted(keys))] if keys else []
                        # shortcut: without the native fix, high-valence Vertex history can omit a branch.
                        generated_uncertain = uncertain or (item.ShapeType() == target.ShapeType() == "Vertex"
                                                            and vertex_faces[item] > 3 and not complete_vertex_history)
                        add(target, generated_keys, generated_uncertain, item)
    return attach(shape, output)


def clean(shape):
    operation = ShapeUpgrade_UnifySameDomain(shape.wrapped, True, True, True)
    operation.AllowInternalEdges(False)
    operation.Build()
    return history(cq.Shape.cast(operation.Shape()), [shape], operation.History())


def boolean(body, tool, kind, feature_id, *, preserve_support=False):
    operation = {"fuse": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "common": BRepAlgoAPI_Common}[kind]()
    if preserve_support:
        operation.SetNonDestructive(True)
    shape = body._bool_op([body], [tool], operation)
    result = history(shape, [body, tool], operation, feature_id)
    # UnifySameDomain can replace finite loft BSpline support with a plane before STEP preservation.
    return result if preserve_support else clean(result)


def edge_treatment(body, edges, size, kind, feature_id):
    operation = BRepFilletAPI_MakeFillet(body.wrapped) if kind == "fillet" else BRepFilletAPI_MakeChamfer(body.wrapped)
    for edge in edges:
        operation.Add(size, edge.wrapped)
    return clean(history(cq.Shape.cast(operation.Shape()), [body], operation, feature_id))


def hollow(body, faces, thickness, feature_id):
    faces = list(faces)
    openings = TopTools_ListOfShape()
    for face in faces:
        openings.Append(face.wrapped)
    operation = BRepOffsetAPI_MakeThickSolid()
    operation.MakeThickSolidByJoin(body.wrapped, openings, thickness, .0001,
                                  Intersection=True, Join=GeomAbs_Arc)
    operation.Build()
    shape = history(cq.Shape.cast(operation.Shape()), [body], operation, feature_id)
    sources = dict(entries(shape))
    for face in faces:
        keys, _ = entries(body).get(face, (frozenset(), True))
        if not keys:
            continue
        for modified in _history_shapes(operation.Modified(face.wrapped)):
            target = cq.Shape.cast(modified)
            if target.ShapeType() == "Face" and target in sources:
                current, uncertain = sources[target]
                # The opening band is a new face, not the removed full-face selection.
                sources[target] = (current.difference(keys) | {
                    source_key("hollow", feature_id, "opening", sorted(keys))}, uncertain)
    return clean(attach(shape, sources))


def copy(shape):
    operation = BRepBuilderAPI_Copy(shape.wrapped, True, False)
    return history(cq.Shape.cast(operation.Shape()), [shape], operation)


def _native_copy_members(shape, kind=None):
    # CadQuery's Edge enumeration omits degenerate edges; copy proof must include them.
    members = []
    for shape_kind in ((kind,) if kind is not None else (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX)):
        mapping = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape.wrapped, shape_kind, mapping)
        members.extend(cq.Shape.cast(mapping.FindKey(i)) for i in range(1, mapping.Extent() + 1))
    return members


def _ellipse_pcurve(face, edge):
    curve = BRepAdaptor_Curve(edge.wrapped)
    ellipse = curve.Ellipse()
    a, b = ellipse.MajorRadius(), ellipse.MinorRadius()
    first, last = curve.FirstParameter(), curve.LastParameter()
    if (not all(math.isfinite(value) for value in (a, b, first, last)) or not a >= b > 0
            or not 0 < last - first <= math.tau + 1e-9 / a
            or not curve.IsPeriodic() or abs(curve.Period() - math.tau) * a > 1e-9
            or len(edge.Vertices()) != (1 if edge.IsClosed() else 2)):
        raise ValueError("planar ellipse has invalid support or finite trim")
    plane = BRepAdaptor_Surface(face.wrapped).Plane()
    center = cq.Vector(*ellipse.Location().Coord()) - cq.Vector(*plane.Location().Coord())
    x, y = cq.Vector(*plane.XAxis().Direction().Coord()), cq.Vector(*plane.YAxis().Direction().Coord())
    normal = cq.Vector(*plane.Axis().Direction().Coord())
    axis = cq.Vector(*ellipse.Axis().Direction().Coord())
    if abs(center.dot(normal)) > 1e-9 or axis.cross(normal).Length * a > 1e-9:
        raise ValueError("ellipse does not lie on its actual planar face")
    ex, ey = cq.Vector(*ellipse.XAxis().Direction().Coord()), cq.Vector(*ellipse.YAxis().Direction().Coord())
    uv_center, uv_x, uv_y = (center.dot(x), center.dot(y)), (ex.dot(x), ex.dot(y)), (ey.dot(x), ey.dot(y))
    if not all(math.isfinite(value) for value in (*uv_center, *uv_x, *uv_y)):
        raise ValueError("planar ellipse has a nonfinite frame")
    return Geom2d_Ellipse(gp_Ax22d(gp_Pnt2d(*uv_center), gp_Dir2d(*uv_x), gp_Dir2d(*uv_y)), a, b)


def _ellipse_pcurve_matches(face, edge):
    try:
        pcurve = BRepAdaptor_Curve2d(edge.wrapped, face.wrapped)
    except RuntimeError:
        return False
    if (pcurve.GetType() != GeomAbs_Ellipse
            or BRep_Tool.Range_s(edge.wrapped) != (pcurve.FirstParameter(), pcurve.LastParameter())):
        return False
    actual, projected = BRepAdaptor_Curve(edge.wrapped).Ellipse(), pcurve.Ellipse()
    plane = BRepAdaptor_Surface(face.wrapped).Plane()
    x, y = cq.Vector(*plane.XAxis().Direction().Coord()), cq.Vector(*plane.YAxis().Direction().Coord())
    u, v = projected.Location().Coord()
    center = cq.Vector(*plane.Location().Coord()) + x * u + y * v
    errors = [(center - cq.Vector(*actual.Location().Coord())).Length]
    for axis3, radius3, axis2, radius2 in (
            (actual.XAxis(), actual.MajorRadius(), projected.XAxis(), projected.MajorRadius()),
            (actual.YAxis(), actual.MinorRadius(), projected.YAxis(), projected.MinorRadius())):
        u, v = axis2.Direction().Coord()
        errors.append(((x * u + y * v) * radius2 - cq.Vector(*axis3.Direction().Coord()) * radius3).Length)
    # C + A*cos(t) + B*sin(t): coefficient errors bound the entire curve, including trims.
    bound = math.fsum(errors)
    return math.isfinite(bound) and bound <= 1e-9


def _cylindrical_ellipse_pcurve(face, edge):
    """Build a bounded-error pcurve when an ellipse's radial projection is the cylinder circle."""
    curve = BRepAdaptor_Curve(edge.wrapped)
    ellipse = curve.Ellipse()
    cylinder = BRepAdaptor_Surface(face.wrapped).Cylinder()
    origin = cq.Vector(*cylinder.Location().Coord())
    x, y, axis = (cq.Vector(*item.Direction().Coord()) for item in
                  (cylinder.XAxis(), cylinder.YAxis(), cylinder.Axis()))
    center = cq.Vector(*ellipse.Location().Coord()) - origin
    avec = cq.Vector(*ellipse.XAxis().Direction().Coord()) * ellipse.MajorRadius()
    bvec = cq.Vector(*ellipse.YAxis().Direction().Coord()) * ellipse.MinorRadius()
    ax, ay, bx, by = avec.dot(x), avec.dot(y), bvec.dot(x), bvec.dot(y)
    radius = cylinder.Radius()
    if not math.isfinite(radius) or radius <= 0:
        return None
    radial_errors = (abs(math.hypot(ax, ay) - radius), abs(math.hypot(bx, by) - radius),
                     abs(ax * bx + ay * by) / radius, abs(center.dot(x)), abs(center.dot(y)))
    if not all(math.isfinite(value) for value in radial_errors) or math.fsum(radial_errors) > 1e-9:
        return None

    first, last = curve.FirstParameter(), curve.LastParameter()
    if (not all(math.isfinite(value) for value in (first, last))
            or not 0 < last - first <= math.tau + 1e-9 / radius
            or not curve.IsPeriodic() or abs(curve.Period() - math.tau) * radius > 1e-9
            or len(edge.Vertices()) != (1 if edge.IsClosed() else 2)):
        return None

    determinant = ax * by - ay * bx
    if not math.isfinite(determinant) or determinant == 0:
        return None
    sign = 1 if determinant > 0 else -1
    offset = math.atan2(ay, ax)
    try:
        old_first = BRepAdaptor_Curve2d(edge.wrapped, face.wrapped).Value(first).X()
    except RuntimeError:
        old_first = None
    if old_first is not None and math.isfinite(old_first):
        offset += math.tau * round((old_first - offset - sign * first) / math.tau)

    cv, av, bv = center.dot(axis), avec.dot(axis), bvec.dot(axis)
    degree, segments = 7, max(1, math.ceil((last - first) / .05))
    boundaries = [first + (last - first) * i / segments for i in range(segments + 1)]
    points, remainder = [], 0.0
    for lo, hi in zip(boundaries, boundaries[1:]):
        mid, span = (lo + hi) / 2, hi - lo
        coefficients = [math.fsum(
            (av * math.cos(mid + k * math.pi / 2) + bv * math.sin(mid + k * math.pi / 2))
            / math.factorial(k) * span ** k * math.comb(k, j) * (-.5) ** (k - j)
            for k in range(j, degree + 1)) + (cv if j == 0 else 0.0) for j in range(degree + 1)]
        ordinates = [math.fsum(coefficients[j] * math.comb(i, j) / math.comb(degree, j)
                               for j in range(i + 1)) for i in range(degree + 1)]
        ordinates[0] = cv + av * math.cos(lo) + bv * math.sin(lo)
        ordinates[-1] = cv + av * math.cos(hi) + bv * math.sin(hi)
        block = [(offset + sign * (lo + span * i / degree), value)
                 for i, value in enumerate(ordinates)]
        points.extend(block if not points else block[1:])
        remainder = max(remainder, math.hypot(av, bv) * (span / 2) ** 8 / math.factorial(8))

    scale = max(1.0, radius, abs(cv), abs(av), abs(bv),
                *(abs(value) for value in (*origin.toTuple(), *ellipse.Location().Coord())))
    error_bound = remainder + 1024 * math.ulp(1.0) * scale
    if not math.isfinite(error_bound) or error_bound > 1e-9:
        raise ValueError("cylindrical ellipse pcurve exceeds the support error budget")

    poles = TColgp_Array1OfPnt2d(1, len(points))
    for index, point in enumerate(points, 1):
        poles.SetValue(index, gp_Pnt2d(*point))
    knots = TColStd_Array1OfReal(1, len(boundaries))
    multiplicities = TColStd_Array1OfInteger(1, len(boundaries))
    for index, value in enumerate(boundaries, 1):
        knots.SetValue(index, value)
        multiplicities.SetValue(index, degree + 1 if index in (1, len(boundaries)) else degree)
    return Geom2d_BSplineCurve(poles, knots, multiplicities, degree)


def _cylindrical_ellipse_pcurve_matches(face, edge):
    try:
        pcurve = BRepAdaptor_Curve2d(edge.wrapped, face.wrapped)
    except RuntimeError:
        return False
    curve = BRepAdaptor_Curve(edge.wrapped)
    first, last = curve.FirstParameter(), curve.LastParameter()
    if BRep_Tool.Range_s(edge.wrapped) != (pcurve.FirstParameter(), pcurve.LastParameter()):
        return False
    surface, maximum = BRepAdaptor_Surface(face.wrapped), 0.0
    for index in range(4097):
        parameter = first + (last - first) * index / 4096
        uv = pcurve.Value(parameter)
        residual = curve.Value(parameter).Distance(surface.Value(uv.X(), uv.Y()))
        if not math.isfinite(residual):
            return False
        maximum = max(maximum, residual)
    return maximum <= 1e-9


def precise_planar_ellipses(shape):
    """Restore precise planar/cylindrical ellipse pcurves; return shape and actual member map."""
    plans = []
    for face in shape.Faces():
        if face.geomType() == "PLANE":
            for edge in face.Edges():
                if edge.geomType() == "ELLIPSE":
                    pcurve = _ellipse_pcurve(face, edge)
                    if not _ellipse_pcurve_matches(face, edge):
                        plans.append((face, edge, pcurve, "planar"))
        elif face.geomType() == "CYLINDER":
            for edge in face.Edges():
                if edge.geomType() == "ELLIPSE" and not _cylindrical_ellipse_pcurve_matches(face, edge):
                    pcurve = _cylindrical_ellipse_pcurve(face, edge)
                    if pcurve is not None:
                        plans.append((face, edge, pcurve, "cylindrical"))
    if not plans:
        return shape, {}
    if not shape.isValid():
        raise ValueError("cannot restore an invalid ellipse shape")
    operation = BRepBuilderAPI_Copy(shape.wrapped, False, False)
    if not operation.IsDone():
        raise ValueError("ellipse pcurve copy failed")
    copied = cq.Shape.cast(operation.Shape())
    originals = _native_copy_members(shape)
    members = {item: item for item in _native_copy_members(copied)}
    original_tshapes = {item.wrapped.TShape() for item in originals}
    if copied.ShapeType() != shape.ShapeType() or len(originals) != len(members):
        raise ValueError("ellipse pcurve copy changed native members")
    mapped, seen = {}, set()
    for parent in originals:
        modified = [cq.Shape.cast(item) for item in _history_shapes(operation.Modified(parent.wrapped))]
        if len(modified) != 1 or len(operation.Generated(parent.wrapped)):
            raise ValueError("ellipse pcurve copy has no unique Modified descendant")
        if modified[0] not in members:
            raise ValueError("ellipse pcurve copy descendant is not an actual member")
        # Modified normalizes orientation; use its actual IsSame member before checking direction.
        child = members[modified[0]]
        if (child.ShapeType() != parent.ShapeType() or child in seen
                or child.wrapped.TShape() in original_tshapes
                or child.wrapped.Orientation() != parent.wrapped.Orientation()):
            raise ValueError("ellipse pcurve copy has unsafe or ambiguous native members")
        old_location, new_location = TopLoc_Location(), TopLoc_Location()
        if parent.ShapeType() == "Edge":
            old_curve = BRep_Tool.Curve_s(parent.wrapped, old_location, 0.0, 0.0)
            new_curve = BRep_Tool.Curve_s(child.wrapped, new_location, 0.0, 0.0)
            degenerated = BRep_Tool.Degenerated_s(parent.wrapped)
            same_curve = (old_curve is None and new_curve is None and degenerated
                          or old_curve is not None and new_curve is not None and old_curve.This() is new_curve.This())
            same_location = (parent.wrapped.Location().IsEqual(child.wrapped.Location()) if old_curve is None
                             else old_location.IsEqual(new_location))
            if (not same_curve or not same_location or degenerated != BRep_Tool.Degenerated_s(child.wrapped)
                    or BRep_Tool.Range_s(parent.wrapped) != BRep_Tool.Range_s(child.wrapped)):
                raise ValueError("ellipse pcurve copy changed its 3D edge")
        elif parent.ShapeType() == "Face":
            old_surface = BRep_Tool.Surface_s(parent.wrapped, old_location)
            new_surface = BRep_Tool.Surface_s(child.wrapped, new_location)
            if old_surface.This() is not new_surface.This() or not old_location.IsEqual(new_location):
                raise ValueError("ellipse pcurve copy changed its surface")
        elif parent.Center().toTuple() != child.Center().toTuple():
            raise ValueError("ellipse pcurve copy changed its vertex")
        mapped[parent] = child
        seen.add(child)
    if seen != set(members):
        raise ValueError("ellipse pcurve copy has unproven members")
    for parent, child in mapped.items():
        if parent.ShapeType() in ("Face", "Edge"):
            kinds = (TopAbs_EDGE, TopAbs_VERTEX) if parent.ShapeType() == "Face" else (TopAbs_VERTEX,)
            for kind in kinds:
                if {mapped[item] for item in _native_copy_members(parent, kind)} != set(_native_copy_members(child, kind)):
                    raise ValueError("ellipse pcurve copy changed native incidence")
    builder = BRep_Builder()
    for face, edge, pcurve, support_kind in plans:
        target_face, target_edge = mapped[face], mapped[edge]
        tolerance, interval = BRep_Tool.Tolerance_s(edge.wrapped), BRep_Tool.Range_s(edge.wrapped)
        if not math.isfinite(tolerance) or tolerance < 0:
            raise ValueError(f"{support_kind} ellipse has an invalid native tolerance")
        builder.UpdateEdge(target_edge.wrapped, pcurve, target_face.wrapped, tolerance)
        builder.Range(target_edge.wrapped, target_face.wrapped, *interval)
        matches = (_ellipse_pcurve_matches(target_face, target_edge) if support_kind == "planar"
                   else _cylindrical_ellipse_pcurve_matches(target_face, target_edge))
        if (BRep_Tool.Tolerance_s(target_edge.wrapped) != tolerance
                or BRep_Tool.Range_s(target_edge.wrapped) != interval
                or not matches):
            raise ValueError("restored ellipse pcurve failed exact support validation")
    if not copied.isValid():
        raise ValueError("restored ellipse pcurve produced an invalid shape")
    return history(copied, [shape], operation), mapped


def transform(shape, transformation):
    operation = BRepBuilderAPI_Transform(shape.wrapped, transformation, True)
    return history(cq.Shape.cast(operation.Shape()), [shape], operation)


def moved(shape, location):
    return attach(shape.moved(location), {item.moved(location): value for item, value in entries(shape).items()})


def translated(shape, delta):
    return moved(shape, cq.Location(delta))


def rotated(shape, origin, axis, angle):
    transformation = gp_Trsf()
    transformation.SetRotation(gp_Ax1(origin.toPnt(), axis.toDir()), math.radians(angle))
    return transform(shape, transformation)


def mirrored(shape, plane, origin):
    transformation = gp_Trsf()
    normal = {"XY": (0, 0, 1), "XZ": (0, 1, 0), "YZ": (1, 0, 0)}[plane]
    transformation.SetMirror(gp_Ax2(gp_Pnt(*origin), gp_Dir(*normal)))
    return transform(shape, transformation)


def subset(shape, source):
    return attach(shape, entries(source))


def _profile_wire(entity_edges, location, *, copy_inputs=False):
    if copy_inputs:
        copied, copied_shapes = {}, {}
        for entity_id, edge in entity_edges.items():
            if edge in copied_shapes:
                copied[entity_id] = copied_shapes[edge]
                continue
            operation = BRepBuilderAPI_Copy(edge.wrapped, False, False)
            target = cq.Shape.cast(operation.Shape())
            modified = [cq.Shape.cast(item) for item in _history_shapes(operation.Modified(edge.wrapped))]
            original_location, copied_location = TopLoc_Location(), TopLoc_Location()
            original_curve = BRep_Tool.Curve_s(edge.wrapped, original_location, 0.0, 0.0)
            copied_curve = BRep_Tool.Curve_s(target.wrapped, copied_location, 0.0, 0.0)
            if (target.ShapeType() != "Edge" or len(modified) != 1 or not target.isSame(modified[0])
                    or original_curve is None or copied_curve is None
                    or original_curve.This() is not copied_curve.This()
                    or BRep_Tool.Range_s(edge.wrapped) != BRep_Tool.Range_s(target.wrapped)
                    or not original_location.IsEqual(copied_location)):
                raise ValueError("profile validation copy has no exact construction descendant")
            copied[entity_id] = target
            copied_shapes[edge] = target
        # MakeWire updates supplied vertices in place; material checks must preserve their authors.
        entity_edges = copied
    # MakeWire.Edge records the exact edge after vertex welding; Wire.combine discards that history.
    builder = BRepBuilderAPI_MakeWire()
    remaining = list(entity_edges.items())
    actual = {}
    while remaining:
        for entity_id, edge in remaining:
            builder.Add(edge.wrapped)
            if builder.IsDone():
                actual[entity_id] = cq.Shape.cast(builder.Edge())
                remaining.remove((entity_id, edge))
                break
        else:
            raise ValueError("profile entities do not form one connected wire")
    wire = cq.Wire(builder.Wire()).moved(location)
    actual = {entity_id: edge.moved(location) for entity_id, edge in actual.items()}
    return wire, actual


def _profile_face(entity_edges, location, *, copy_inputs=True, solver_wire=None, vertex_contributors=None):
    if solver_wire is not None:
        wire, actual = _loft_profile_wire(entity_edges, location, solver_wire=solver_wire,
                                          vertex_contributors=vertex_contributors)
    else:
        wire, actual = (_profile_wire(entity_edges, location, copy_inputs=True) if copy_inputs
                        else _profile_wire(entity_edges, location))
    # Keep CadQuery's two fixing stages on one history context; shared internal edges can disappear.
    context = ShapeBuild_ReShape()
    wire_fixer = ShapeFix_Shape(wire.wrapped)
    wire_fixer.SetContext(context)
    wire_fixer.Perform()
    builder = BRepBuilderAPI_MakeFace(TopoDS.Wire_s(wire_fixer.Shape()), True)
    builder.Build()
    if not builder.IsDone():
        raise ValueError("profile does not form a planar face")
    face_fixer = ShapeFix_Face(builder.Face())
    face_fixer.SetContext(context)
    face_fixer.FixOrientation()
    face_fixer.Perform()
    face = cq.Face(face_fixer.Result())
    members, resolved = set(face.Edges()), {}
    split_edges = set()
    for entity_id, edge in actual.items():
        replacement = context.Apply(edge.wrapped)
        if not replacement.IsNull():
            target = cq.Shape.cast(replacement)
            descendants = [item for item in target.Edges() if item in members]
            if descendants:
                resolved[entity_id] = (descendants[0] if target.ShapeType() == "Edge" else
                                       cq.Compound.makeCompound(descendants))
                if target.ShapeType() != "Edge":
                    split_edges.update(descendants)

    def parameters(edge):
        curve_location, surface_location = TopLoc_Location(), TopLoc_Location()
        curve = BRep_Tool.Curve_s(edge.wrapped, curve_location, 0.0, 0.0)
        surface = BRep_Tool.Surface_s(face.wrapped, surface_location)
        pcurve = BRep_Tool.CurveOnSurface_s(edge.wrapped, face.wrapped, 0.0, 0.0)
        if isinstance(pcurve, Geom2d_Line):
            line = pcurve.Lin2d()
            support = ("line", line.Location().Coord(), line.Direction().Coord())
        elif isinstance(pcurve, Geom2d_Circle):
            circle = pcurve.Circ2d()
            support = ("circle", circle.Location().Coord(), circle.Radius(),
                       circle.Position().XDirection().Coord(), circle.Position().YDirection().Coord())
        else:
            raise ValueError("split profile edge has unproven pcurve support")
        trim = BRep_Tool.Range_s(edge.wrapped), BRep_Tool.Range_s(edge.wrapped, face.wrapped)
        if (curve is None or surface is None or trim[0] != trim[1]
                or not all(math.isfinite(value) for value in trim[0]) or trim[0][0] >= trim[0][1]):
            raise ValueError("split profile edge has inconsistent finite parameters")
        return curve, curve_location, surface, surface_location, (support, trim, BRep_Tool.Tolerance_s(edge.wrapped))

    for edge in split_edges:
        if BRep_Tool.SameParameter_s(edge.wrapped) and BRep_Tool.SameRange_s(edge.wrapped):
            continue
        before = parameters(edge)
        # OCCT SplitEdge clears these flags; heal only while preserving the entire finite support.
        ShapeFix_Edge().FixSameParameter(edge.wrapped, face.wrapped, BRep_Tool.Tolerance_s(edge.wrapped))
        after = parameters(edge)
        if (before[0].This() is not after[0].This() or not before[1].IsEqual(after[1])
                or before[2].This() is not after[2].This() or not before[3].IsEqual(after[3])
                or before[4] != after[4] or not BRep_Tool.SameParameter_s(edge.wrapped)
                or not BRep_Tool.SameRange_s(edge.wrapped)):
            raise ValueError("split profile edge repair changes finite support")
    if vertex_contributors is not None:
        final_vertices, contributors = set(face.Vertices()), {}
        for vertex, originals in vertex_contributors.items():
            replacement = context.Apply(vertex.wrapped)
            if replacement.IsNull():
                raise ValueError("welded profile vertex has no face descendant")
            target = cq.Shape.cast(replacement)
            modified = [cq.Shape.cast(item) for item in _history_shapes(context.History().Modified(vertex.wrapped))]
            if (target.ShapeType() != "Vertex" or target not in final_vertices
                    or not (target.isSame(vertex) or any(target.isSame(item) for item in modified))):
                raise ValueError("welded profile vertex has no actual face history")
            contributors.setdefault(target, set()).update(originals)
        if set(contributors) != final_vertices:
            raise ValueError("welded profile has unproven face vertices")
        vertex_contributors.clear()
        vertex_contributors.update(contributors)
    face, copied_members = precise_planar_ellipses(face)
    if copied_members:
        resolved = {entity_id: (copied_members[item] if item.ShapeType() == "Edge" else
                                cq.Compound.makeCompound([copied_members[edge] for edge in item.Edges()]))
                    for entity_id, item in resolved.items()}
        if vertex_contributors is not None:
            contributors = {copied_members[vertex]: originals for vertex, originals in vertex_contributors.items()}
            vertex_contributors.clear()
            vertex_contributors.update(contributors)
    return face, resolved


def _author_vertex_roles(profile, actual, authors, location):
    edge_sets = {entity_id: frozenset(item.Edges()) for entity_id, item in actual.items()}
    groups = {}
    for vertex in profile.Vertices():
        adjacent = tuple(sorted(entity_id for entity_id, edges in edge_sets.items()
                                if any(vertex in edge.Vertices() for edge in edges)))
        if any(actual[entity_id].ShapeType() != "Edge" for entity_id in adjacent):
            # A native split point is not an authored endpoint.
            proven = True
            for entity_id in adjacent:
                if entity_id not in authors:
                    proven = False
                    break
                original = authors[entity_id].moved(location)
                original_location = TopLoc_Location()
                original_curve = BRep_Tool.Curve_s(original.wrapped, original_location, 0.0, 0.0)
                for edge in edge_sets[entity_id]:
                    if vertex not in edge.Vertices():
                        continue
                    target_location = TopLoc_Location()
                    target_curve = BRep_Tool.Curve_s(edge.wrapped, target_location, 0.0, 0.0)
                    if (original_curve is None or target_curve is None
                            or original_curve.This() is not target_curve.This()
                            or not original_location.IsEqual(target_location)
                            or BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped) not in BRep_Tool.Range_s(original.wrapped)):
                        proven = False
            if not proven:
                continue
        # A circle's seam is a parametrization detail, not an authored sketch vertex.
        if len({edge_sets[entity_id] for entity_id in adjacent}) > 1:
            groups.setdefault(adjacent, []).append(vertex)
    profile_edges = profile.Edges()
    for adjacent, vertices in groups.items():
        roles = {}
        if (len(vertices) > 1 and all(actual[entity_id].ShapeType() == "Edge" for entity_id in adjacent)
                and len({actual[entity_id] for entity_id in adjacent}) == len(adjacent)):
            proven = True
            for vertex in vertices:
                incident = {edge for edge in profile_edges if vertex in edge.Vertices()}
                if incident != {actual[entity_id] for entity_id in adjacent}:
                    proven = False
                    break
            for entity_id in adjacent:
                if not proven or entity_id not in authors:
                    proven = False
                    break
                original, target = authors[entity_id].moved(location), actual[entity_id]
                original_location, target_location = TopLoc_Location(), TopLoc_Location()
                original_curve = BRep_Tool.Curve_s(original.wrapped, original_location, 0.0, 0.0)
                target_curve = BRep_Tool.Curve_s(target.wrapped, target_location, 0.0, 0.0)
                if (original_curve is None or target_curve is None
                        or original_curve.This() is not target_curve.This()
                        or BRep_Tool.Range_s(original.wrapped) != BRep_Tool.Range_s(target.wrapped)
                        or not original_location.IsEqual(target_location)):
                    proven = False
                    break
            if proven:
                for entity_id in adjacent:
                    edge = actual[entity_id]
                    if edge.IsClosed() or len(edge.Vertices()) != 2:
                        continue
                    first, last = BRep_Tool.Range_s(edge.wrapped)
                    endpoints = {vertex: ("first" if parameter == first else "last" if parameter == last else None)
                                 for vertex in vertices
                                 for parameter in [BRep_Tool.Parameter_s(vertex.wrapped, edge.wrapped)]}
                    if len(vertices) == 2 and set(endpoints.values()) == {"first", "last"}:
                        roles = {vertex: [*adjacent, "endpoint", entity_id, role]
                                 for vertex, role in endpoints.items()}
                        break
        for vertex in vertices:
            # Preserve old unique keys; ambiguous author sets need proven endpoint subdivision.
            yield vertex, list(adjacent), roles.get(vertex, list(adjacent))


def _template_sources(shape, face_roles, origin):
    sources = {}
    for face, role in face_roles:
        keys, uncertain = sources.get(face, (frozenset(), False))
        sources[face] = (keys | {source_key("template", origin, "face", role)}, uncertain)
    attach(shape, sources)
    sources = dict(entries(shape))
    face_edges = [(face, face.Edges()) for face in shape.Faces()]
    for edge in shape.Edges():
        adjacent = [face for face, edges in face_edges if edge in edges]
        # A seam or an unproven adjacent face cannot identify a template boundary.
        if len(adjacent) != 2 or any(face not in sources for face in adjacent):
            continue
        keys = sorted({key for face in adjacent for key in sources[face][0]})
        sources[edge] = ({source_key("template", origin, "edge", keys)},
                         any(sources[face][1] for face in adjacent))
    sources = dict(entries(attach(shape, sources)))
    edge_vertices = [(edge, edge.Vertices()) for edge in shape.Edges()]
    for vertex in shape.Vertices():
        adjacent = [edge for edge, vertices in edge_vertices if vertex in vertices]
        if len(adjacent) < 2 or any(edge not in sources for edge in adjacent):
            continue
        keys = sorted({key for edge in adjacent for key in sources[edge][0]})
        sources[vertex] = ({source_key("template", origin, "vertex", keys)},
                           any(sources[edge][1] for edge in adjacent))
    return attach(shape, sources)


def box(length, width, height, origin):
    operation = BRepPrimAPI_MakeBox(length, width, height)
    shape = cq.Shape.cast(operation.Shape())
    roles = [(cq.Shape.cast(getattr(operation, name + "Face")()), name)
             for name in ("Bottom", "Top", "Left", "Right", "Front", "Back")]
    return _template_sources(shape, roles, origin)


def cylinder_or_cone(bottom_radius, top_radius, height, origin):
    if bottom_radius == top_radius:
        operation = BRepPrimAPI_MakeCylinder(bottom_radius, height)
        primitive = operation.Cylinder()
    else:
        operation = BRepPrimAPI_MakeCone(bottom_radius, top_radius, height)
        primitive = operation.Cone()
    shape = cq.Shape.cast(operation.Shape())
    roles = [(cq.Shape.cast(face), role) for face, role in
             ((primitive.BottomFace(), "Bottom"), (primitive.TopFace(), "Top"),
              (primitive.LateralFace(), "Side")) if not face.IsNull()]
    return _template_sources(shape, roles, origin)


def template_ring(outer_edges, inner_edges, height, origin):
    outer, actual_outer = _profile_wire(outer_edges, cq.Location())
    inner, actual_inner = _profile_wire(inner_edges, cq.Location())
    face = cq.Face.makeFromWires(outer, [inner])
    operation = BRepPrimAPI_MakePrism(face.wrapped, cq.Vector(0, 0, height).wrapped, True)
    shape = cq.Shape.cast(operation.Shape())
    roles = [(cq.Shape.cast(operation.FirstShape()), "Bottom"),
             (cq.Shape.cast(operation.LastShape()), "Top")]
    for prefix, actual in (("Outer", actual_outer), ("Inner", actual_inner)):
        for role, edge in actual.items():
            for generated in _history_shapes(operation.Generated(edge.wrapped)):
                target = cq.Shape.cast(generated)
                if target.ShapeType() == "Face":
                    roles.append((target, prefix + role))
    return _template_sources(shape, roles, origin)


def template_solid(bottom_edges, top_edges, height, origin, direction=None):
    face, actual = _profile_face(bottom_edges, cq.Location())
    if top_edges is None:
        direction = cq.Vector(0, 0, height) if direction is None else direction
        operation = BRepPrimAPI_MakePrism(face.wrapped, direction.wrapped, True)
    else:
        top, _ = _profile_wire(top_edges, cq.Location())
        operation = BRepOffsetAPI_ThruSections(True, True)
        operation.AddWire(face.outerWire().wrapped)
        operation.AddWire(top.wrapped)
        operation.Build()
    shape = cq.Shape.cast(operation.Shape())
    roles = [(cq.Shape.cast(operation.FirstShape()), "Bottom"),
             (cq.Shape.cast(operation.LastShape()), "Top")]
    for role, edge in ((role, edge) for role, item in actual.items() for edge in item.Edges()):
        for generated in _history_shapes(operation.Generated(edge.wrapped)):
            target = cq.Shape.cast(generated)
            if target.ShapeType() == "Face":
                roles.append((target, role))
    return _template_sources(shape, roles, origin)


def prism(entity_edges, location, direction, feature_id, sketch_id, generation=None, *, solver_wire=None):
    vertex_contributors = {} if solver_wire is not None else None
    face, actual = _profile_face(entity_edges, location, solver_wire=solver_wire,
                                 vertex_contributors=vertex_contributors)
    operation = BRepPrimAPI_MakePrism(face.wrapped, direction.wrapped, True)
    shape = cq.Shape.cast(operation.Shape())
    sources = {}

    def seed(item, *role, uncertain=False):
        if not item.IsNull():
            origin = ["prism", feature_id, sketch_id]
            if generation:
                origin.append(generation)
            target = cq.Shape.cast(item)
            previous, was_uncertain = sources.get(target, (frozenset(), False))
            sources[target] = (previous | {source_key(*origin, *role)}, uncertain or was_uncertain)

    seed(operation.FirstShape(), "cap", "start")
    seed(operation.LastShape(), "cap", "end")
    for entity_id, edge in ((entity_id, edge) for entity_id, item in actual.items() for edge in item.Edges()):
        seed(operation.FirstShape(edge.wrapped), "entity", entity_id, "start")
        seed(operation.LastShape(edge.wrapped), "entity", entity_id, "end")
        for generated in _history_shapes(operation.Generated(edge.wrapped)):
            seed(generated, "entity", entity_id, "side")
    for vertex, _, role in _author_vertex_roles(face, actual, entity_edges, location):
        uncertain = vertex_contributors is not None and len(vertex_contributors[vertex]) > 1
        seed(operation.FirstShape(vertex.wrapped), "vertex", role, "start", uncertain=uncertain)
        seed(operation.LastShape(vertex.wrapped), "vertex", role, "end", uncertain=uncertain)
        for generated in _history_shapes(operation.Generated(vertex.wrapped)):
            seed(generated, "vertex", role, uncertain=uncertain)
    return attach(shape, sources)


def revolve(entity_edges, location, axis_start, axis_end, angle_degrees, feature_id, sketch_id, generation=None):
    face, actual = _profile_face(entity_edges, location)
    axis = gp_Ax1(axis_start.toPnt(), (axis_end - axis_start).toDir())
    operation = BRepPrimAPI_MakeRevol(face.wrapped, axis, math.radians(angle_degrees), True)
    shape = cq.Shape.cast(operation.Shape())
    sources = {}
    origin = ["revolve", feature_id, sketch_id]
    if generation:
        origin.append(generation)

    def seed(item, *role):
        if item.IsNull():
            return
        target = cq.Shape.cast(item)
        if target.ShapeType() == "Edge" and BRep_Tool.Degenerated_s(target.wrapped):
            return
        previous, uncertain = sources.get(target, (frozenset(), False))
        # A closed turn or an edge on the axis can share start/end topology; retain both roles.
        sources[target] = (previous | {source_key(*origin, *role)}, uncertain)

    seed(operation.FirstShape(), "cap", "start")
    seed(operation.LastShape(), "cap", "end")
    for entity_id, edge in ((entity_id, edge) for entity_id, item in actual.items() for edge in item.Edges()):
        seed(operation.FirstShape(edge.wrapped), "entity", entity_id, "start")
        seed(operation.LastShape(edge.wrapped), "entity", entity_id, "end")
        for generated in _history_shapes(operation.Generated(edge.wrapped)):
            seed(generated, "entity", entity_id, "side")
    for vertex, _, role in _author_vertex_roles(face, actual, entity_edges, location):
        seed(operation.FirstShape(vertex.wrapped), "vertex", role, "start")
        seed(operation.LastShape(vertex.wrapped), "vertex", role, "end")
        for generated in _history_shapes(operation.Generated(vertex.wrapped)):
            seed(generated, "vertex", role)
    return attach(shape, sources)


def sweep(profile_edges, profile_location, path_edges, path_location,
          feature_id, profile_id, path_id, generation=None, *, solver_path_wire=None):
    profile_face, actual = (_profile_face(profile_edges, profile_location, copy_inputs=True)
                            if solver_path_wire is not None else _profile_face(profile_edges, profile_location))
    if profile_face.innerWires():
        raise ValueError("sweep profile contains inner wires")
    profile = profile_face.outerWire()
    contributors = {} if solver_path_wire is not None else None
    path, actual_path = (_loft_profile_wire(path_edges, path_location, solver_wire=solver_path_wire,
                                          vertex_contributors=contributors, closed=False)
                         if solver_path_wire is not None else _profile_wire(path_edges, path_location))
    operation = BRepOffsetAPI_MakePipeShell(path.wrapped)
    operation.SetMode(False)
    operation.SetTransitionMode(BRepBuilderAPI_TransitionMode.BRepBuilderAPI_Transformed)
    operation.Add(profile.wrapped, False, False)
    operation.Build()
    operation.MakeSolid()
    shape = cq.Shape.cast(operation.Shape())
    sources = {}
    origin = ["sweep", feature_id, profile_id, path_id]
    if generation:
        origin.append(generation)

    def seed(item, *role, uncertain=False):
        if item.IsNull():
            return
        target = cq.Shape.cast(item)
        if target.ShapeType() == "Edge" and BRep_Tool.Degenerated_s(target.wrapped):
            return
        previous, was_uncertain = sources.get(target, (frozenset(), False))
        sources[target] = (previous | {source_key(*origin, *role)}, uncertain or was_uncertain)

    caps = [(role, cq.Shape.cast(item)) for role, item in
            (("start", operation.FirstShape()), ("end", operation.LastShape()))
            if not item.IsNull() and cq.Shape.cast(item).ShapeType() == "Face"]
    for role, cap in caps:
        seed(cap.wrapped, "cap", role)
    path_faces = {entity_id: {cq.Shape.cast(item) for item in _history_shapes(operation.Generated(edge.wrapped))
                             if cq.Shape.cast(item).ShapeType() == "Face"}
                  for entity_id, edge in actual_path.items()}
    path_vertices = list(_author_vertex_roles(path, actual_path, path_edges, path_location))
    for entity_id, edge in ((entity_id, edge) for entity_id, item in actual.items() for edge in item.Edges()):
        sides = {cq.Shape.cast(item) for item in _history_shapes(operation.Generated(edge.wrapped))
                 if cq.Shape.cast(item).ShapeType() == "Face"}
        # One section edge can generate several segments; both builder relations identify each side.
        for path_entity, faces in path_faces.items():
            for side in sides & faces:
                seed(side.wrapped, "entity", entity_id, "path", path_entity, "side")
        for role, cap in caps:
            cap_edges = set(cap.Edges())
            for side in sides:
                for boundary in set(side.Edges()) & cap_edges:
                    seed(boundary.wrapped, "entity", entity_id, role)
        side_edges = {boundary for side in sides for boundary in side.Edges()}
        for vertex, _, role in path_vertices:
            station = {cq.Shape.cast(item) for item in _history_shapes(operation.Generated(vertex.wrapped))
                       if cq.Shape.cast(item).ShapeType() == "Edge"}
            for boundary in station & side_edges:
                seed(boundary.wrapped, "entity", entity_id, "path_vertex", role,
                     uncertain=contributors is not None and len(contributors[vertex]) > 1)
    for vertex, _, role in _author_vertex_roles(profile, actual, profile_edges, profile_location):
        tracks = {cq.Shape.cast(item) for item in _history_shapes(operation.Generated(vertex.wrapped))
                  if cq.Shape.cast(item).ShapeType() == "Edge"}
        for path_entity, faces in path_faces.items():
            boundaries = {edge for face in faces for edge in face.Edges()}
            for track in tracks & boundaries:
                seed(track.wrapped, "vertex", role, "path", path_entity)
    shape = attach(shape, sources)
    if solver_path_wire is None:
        return shape
    shape = copy(shape)
    builder = BRep_Builder()
    for edge in shape.Edges():
        if edge.geomType() != "LINE":
            continue
        line = BRepAdaptor_Curve(edge.wrapped).Line()
        endpoints = (TopExp.FirstVertex_s(edge.wrapped), TopExp.LastVertex_s(edge.wrapped))
        if any(line.Distance(BRep_Tool.Pnt_s(vertex)) > BRep_Tool.Tolerance_s(vertex) for vertex in endpoints):
            raise ValueError("welded sweep vertex is outside its curve tolerance")
        parameters = tuple(ElCLib.Parameter_s(line, BRep_Tool.Pnt_s(vertex)) for vertex in endpoints)
        if not all(math.isfinite(value) for value in parameters) or parameters[0] >= parameters[1]:
            raise ValueError("welded sweep has invalid curve parameters")
        if parameters != BRep_Tool.Range_s(edge.wrapped):
            # STEP must use the final vertex parameters on this isolated result.
            builder.Range(edge.wrapped, *parameters)
            for vertex, parameter in zip(endpoints, parameters):
                builder.UpdateVertex(vertex, parameter, edge.wrapped, BRep_Tool.Tolerance_s(vertex))
    return shape


def _loft_profile_wire(entity_edges, location, *, solver_wire=None, vertex_contributors=None, closed=True,
                       normalize_trim=True):
    if not normalize_trim and (solver_wire is None or vertex_contributors is None):
        raise ValueError("retained loft trim requires explicit solver history")
    if not closed and (solver_wire is None or vertex_contributors is None or len(entity_edges) != 2
                       or any(edge.geomType() != "LINE" for edge in entity_edges.values())):
        raise ValueError("open welded path requires two LINE authors and explicit solver history")
    inputs, outputs = TopTools_HSequenceOfShape(), TopTools_HSequenceOfShape()
    for edge in entity_edges.values():
        builder, wire = BRep_Builder(), TopoDS_Wire()
        builder.MakeWire(wire)
        builder.Add(wire, edge.wrapped)
        inputs.Append(wire)
    vertices = TopTools_DataMapOfShapeShape()
    ShapeAnalysis_FreeBounds.ConnectWiresToWires_s(inputs, 1e-6, False, outputs, vertices)
    if outputs.Length() != 1:
        raise ValueError("loft profile does not form one connected wire")
    # Smooth lofts require the actual solved wire's order and directions.
    legacy = cq.Wire(outputs.Value(1)) if solver_wire is None else solver_wire
    if solver_wire is not None and (not isinstance(solver_wire, cq.Wire)
                                   or solver_wire.IsClosed() != closed or not solver_wire.isValid()):
        raise ValueError(f"loft reference is not one valid {'closed' if closed else 'open'} solver wire")
    reshape = BRepTools_ReShape()
    for edge in entity_edges.values():
        for vertex in edge.Vertices():
            current, visited = vertex.wrapped, set()
            while vertices.IsBound(current):
                target = vertices.Find(current)
                if target.IsSame(current):
                    break
                if cq.Shape.cast(current) in visited:
                    raise ValueError("loft profile vertex history is cyclic")
                visited.add(cq.Shape.cast(current))
                reshape.Replace(current.Oriented(TopAbs_FORWARD), target.Oriented(TopAbs_FORWARD))
                current = target
    actual = {}
    for entity_id, edge in entity_edges.items():
        replacement = reshape.Apply(edge.wrapped)
        if replacement.IsNull():
            raise ValueError("loft profile author has no descendant")
        descendant = cq.Shape.cast(replacement)
        modified = [cq.Shape.cast(item) for item in _history_shapes(reshape.History().Modified(edge.wrapped))]
        if (descendant.ShapeType() != "Edge" or not
                (descendant.isSame(edge) or any(descendant.isSame(item) for item in modified))):
            raise ValueError("loft profile descendant has no construction history")
        actual[entity_id] = descendant

    def curve_record(edge):
        placement = TopLoc_Location()
        curve = BRep_Tool.Curve_s(edge.wrapped, placement, 0.0, 0.0)
        if curve is None:
            raise ValueError("loft profile has no curve context")
        return curve, curve.This(), BRep_Tool.Range_s(edge.wrapped), placement

    records = {entity_id: curve_record(edge) for entity_id, edge in entity_edges.items()}

    def ordered_edges(profile):
        members, ordered = set(profile.Edges()), []
        explorer = BRepTools_WireExplorer(profile.wrapped)
        while explorer.More():
            ordered.append(cq.Shape.cast(explorer.Current()))
            if len(ordered) > len(members):
                raise ValueError("loft profile traversal repeats its actual edges")
            explorer.Next()
        if len(ordered) != len(members) or set(ordered) != members:
            raise ValueError("loft profile traversal does not contain all actual edges")
        return ordered

    def vertex_groups(edges):
        representatives, groups = [], []
        endpoint_index = 0
        for edge in edges:
            for vertex in (TopExp.FirstVertex_s(edge.wrapped, True), TopExp.LastVertex_s(edge.wrapped, True)):
                if vertex.IsNull():
                    raise ValueError("loft profile has no actual endpoint")
                group = next((index for index, other in enumerate(representatives) if vertex.IsSame(other)), None)
                if group is None:
                    group = len(groups)
                    representatives.append(vertex)
                    groups.append([])
                groups[group].append(endpoint_index)
                endpoint_index += 1
        return groups

    reference_edges = ordered_edges(legacy)
    if not closed and (len(reference_edges) != 2 or len(legacy.Vertices()) != 3
                       or sorted(map(len, vertex_groups(reference_edges))) != [1, 1, 2]):
        raise ValueError("open welded path does not have two actual endpoints and one joint")
    builder, wire, used = BRep_Builder(), TopoDS_Wire(), set()
    ordered_authors = []
    builder.MakeWire(wire)
    for edge in reference_edges:
        record = curve_record(edge)
        # Curve context determines assembly order only; each new member comes from formal Modified history.
        candidates = [entity_id for entity_id, original in records.items()
                      if original[1] is record[1] and original[2] == record[2]
                      and original[3].IsEqual(record[3])]
        if len(candidates) != 1 or candidates[0] in used:
            raise ValueError("loft connector assembly correspondence is not one-to-one")
        entity_id = candidates[0]
        used.add(entity_id)
        ordered_authors.append(entity_id)
        descendant = curve_record(actual[entity_id])
        if (descendant[1] is not record[1] or descendant[2] != record[2]
                or not descendant[3].IsEqual(record[3])):
            raise ValueError("loft descendant does not retain its solver curve context")
        builder.Add(wire, actual[entity_id].wrapped.Oriented(edge.wrapped.Orientation()))
    wire.Closed(legacy.wrapped.Closed())
    result = cq.Wire(wire)
    if (used != set(entity_edges) or result.IsClosed() != closed or not result.isValid()
            or not all(edge in set(result.Edges()) for edge in actual.values())):
        raise ValueError("loft profile does not retain all actual author descendants")
    result_edges = ordered_edges(result)
    if (any(not target.isSame(actual[entity_id]) or target.wrapped.Orientation() != reference.wrapped.Orientation()
            for target, entity_id, reference in zip(result_edges, ordered_authors, reference_edges))
            or vertex_groups(result_edges) != vertex_groups(reference_edges)):
        raise ValueError("loft profile does not retain its solver endpoint connections")
    if vertex_contributors is not None:
        # Loft builders update endpoint tolerances; copy the proven wire before exposing it to them.
        operation = BRepBuilderAPI_Copy(result.wrapped, False, False)
        copied = cq.Shape.cast(operation.Shape())
        if copied.ShapeType() != "Wire" or copied.IsClosed() != closed or not copied.isValid():
            raise ValueError(f"welded profile copy is not a valid {'closed' if closed else 'open'} wire")
        copied_edges, copied_vertices = set(copied.Edges()), set(copied.Vertices())
        copied_actual, vertex_copies = {}, {}
        for entity_id, edge in actual.items():
            modified = [cq.Shape.cast(item) for item in _history_shapes(operation.Modified(edge.wrapped))]
            if len(modified) != 1 or modified[0] not in copied_edges:
                raise ValueError("welded profile copy has no actual edge history")
            original, target = curve_record(edge), curve_record(modified[0])
            if original[1] is not target[1] or original[2] != target[2] or not original[3].IsEqual(target[3]):
                raise ValueError("welded profile copy changed its curve context")
            copied_actual[entity_id] = modified[0]
        for vertex in result.Vertices():
            modified = [cq.Shape.cast(item) for item in _history_shapes(operation.Modified(vertex.wrapped))]
            if len(modified) != 1 or modified[0] not in copied_vertices:
                raise ValueError("welded profile copy has no actual vertex history")
            vertex_copies[vertex] = modified[0]
        if set(copied_actual.values()) != copied_edges or set(vertex_copies.values()) != copied_vertices:
            raise ValueError("welded profile copy has unproven members")
        members = set(result.Vertices())
        for vertex in {vertex for edge in entity_edges.values() for vertex in edge.Vertices()}:
            replacement = reshape.Apply(vertex.wrapped)
            if replacement.IsNull():
                raise ValueError("welded profile vertex has no construction descendant")
            target = cq.Shape.cast(replacement)
            modified = [cq.Shape.cast(item) for item in _history_shapes(reshape.History().Modified(vertex.wrapped))]
            if (target.ShapeType() != "Vertex" or target not in members
                    or not (target.isSame(vertex) or any(target.isSame(item) for item in modified))):
                raise ValueError("welded profile vertex has no actual construction history")
            vertex_contributors.setdefault(vertex_copies[target].moved(location), set()).add(vertex)
        if set(vertex_contributors) != {vertex.moved(location) for vertex in copied_vertices}:
            raise ValueError("welded profile has unproven construction vertices")
        result, actual = copied, copied_actual
        for entity_id, edge in actual.items():
            if edge.geomType() != "LINE":
                raise ValueError("welded prism trim repair requires straight edges")
            line = BRepAdaptor_Curve(edge.wrapped).Line()
            endpoints = (TopExp.FirstVertex_s(edge.wrapped), TopExp.LastVertex_s(edge.wrapped))
            if any(line.Distance(BRep_Tool.Pnt_s(vertex)) > BRep_Tool.Tolerance_s(vertex) for vertex in endpoints):
                raise ValueError("welded vertex is outside its curve tolerance")
            parameters = tuple(ElCLib.Parameter_s(line, BRep_Tool.Pnt_s(vertex)) for vertex in endpoints)
            if not all(math.isfinite(value) for value in parameters) or parameters[0] >= parameters[1]:
                raise ValueError("welded prism has invalid curve parameters")
            if not normalize_trim:
                reference = reference_edges[ordered_authors.index(entity_id)]
                original_endpoints = (TopExp.FirstVertex_s(reference.wrapped), TopExp.LastVertex_s(reference.wrapped))
                if any(not math.isfinite(distance) or distance > 1e-9
                       for distance in (BRep_Tool.Pnt_s(target).Distance(BRep_Tool.Pnt_s(original))
                                        for target, original in zip(endpoints, original_endpoints))):
                    raise ValueError("loft descendant changed its actual solver endpoint")
                if any(BRep_Tool.Parameter_s(target, edge.wrapped)
                       != BRep_Tool.Parameter_s(original, reference.wrapped)
                       for target, original in zip(endpoints, original_endpoints)):
                    raise ValueError("loft descendant changed its actual solver endpoint parameter")
            if normalize_trim and parameters != BRep_Tool.Range_s(edge.wrapped):
                if any(edge.isSame(author) for author in entity_edges.values()):
                    raise ValueError("welded trim repair cannot modify an original author")
                # STEP uses the welded vertex parameters; normalize only proven new descendants.
                builder.Range(edge.wrapped, *parameters)
                for vertex, parameter in zip(endpoints, parameters):
                    builder.UpdateVertex(vertex, parameter, edge.wrapped, BRep_Tool.Tolerance_s(vertex))
        if not result.isValid():
            raise ValueError("welded prism trim repair produced an invalid wire")
    return result.moved(location), {entity_id: edge.moved(location) for entity_id, edge in actual.items()}


def _loft_boundary(shape, membranes, caps):
    reshape = BRepTools_ReShape()
    for face in membranes:
        reshape.Remove(face.wrapped)
    removed = history(cq.Shape.cast(reshape.Apply(shape.wrapped)), [shape], reshape.History())
    context = ShapeBuild_ReShape()
    for face, expected in caps:
        if face not in removed.Faces():
            raise ValueError("loft repair has no actual cap")
        fixer = ShapeFix_Face(face.wrapped)
        fixer.SetContext(context)
        fixer.FixOrientation()
        fixer.Perform()
        repaired = cq.Face(fixer.Result())
        if (not repaired.isValid() or area(repaired.cut(expected)) > 1e-6
                or area(expected.cut(repaired)) > 1e-6):
            raise ValueError("loft cap repair changes the authored material")
        if not repaired.isSame(face):
            context.Replace(face.wrapped, repaired.wrapped)
    capped = history(cq.Shape.cast(context.Apply(removed.wrapped)), [removed], context.History())
    sewing = BRepBuilderAPI_Sewing(1e-6)
    sewing.Add(capped.wrapped)
    sewing.Perform()

    def modified(item):
        targets = []
        if sewing.IsModified(item):
            targets.append(sewing.Modified(item))
        if sewing.IsModifiedSubShape(item):
            targets.append(sewing.ModifiedSubShape(item))
        return [target for target in targets if not target.IsNull()]

    sewn_shape = sewing.SewedShape()
    if sewn_shape.IsNull() or sewing.NbFreeEdges() or sewing.NbMultipleEdges():
        raise ValueError("loft boundary does not form a closed manifold shell")
    sewn = history(cq.Shape.cast(sewn_shape), [capped], SimpleNamespace(Modified=modified))
    if len(sewn.Shells()) != 1:
        raise ValueError("loft boundary does not form one shell")
    fixed = cq.Solid.makeSolid(sewn.Shells()[0])
    BRepLib.OrientClosedSolid_s(fixed.wrapped)
    if not fixed.isValid() or not math.isclose(volume(fixed), volume(shape), rel_tol=1e-7, abs_tol=1e-6):
        raise ValueError("loft boundary repair does not preserve valid material")
    return attach(fixed, entries(sewn))


def _full_ellipse_profile(profile):
    wire, actual = profile
    if wire.ShapeType() != "Wire" or len(actual) != 1:
        return False
    edge = next(iter(actual.values()))
    if edge.geomType() != "ELLIPSE" or not edge.IsClosed() or len(edge.Vertices()) != 1:
        return False
    if set(_native_copy_members(wire)) != {edge, *_native_copy_members(edge, TopAbs_VERTEX)}:
        return False
    curve = BRepAdaptor_Curve(edge.wrapped)
    return (curve.IsPeriodic() and abs(curve.Period() - math.tau) * curve.Ellipse().MajorRadius() <= 1e-9
            and abs(curve.LastParameter() - curve.FirstParameter() - math.tau) * curve.Ellipse().MajorRadius() <= 1e-9)


def _nurbs_loft_profile(wire, actual):
    if not _full_ellipse_profile((wire, actual)):
        raise ValueError("exact ellipse loft conversion requires one complete source ellipse")
    operation = BRepBuilderAPI_NurbsConvert(wire.wrapped, True)
    if not operation.IsDone():
        raise ValueError("ellipse loft conversion failed")
    converted = cq.Shape.cast(operation.Shape())
    originals = _native_copy_members(wire)
    members = {item: item for item in _native_copy_members(converted)}
    original_tshapes = {item.wrapped.TShape() for item in originals}
    if converted.ShapeType() != "Wire" or not converted.isValid() or len(originals) != len(members):
        raise ValueError("ellipse loft conversion changed native members")
    mapped = {}
    for parent in originals:
        modified = [cq.Shape.cast(item) for item in _history_shapes(operation.Modified(parent.wrapped))]
        if len(modified) != 1 or len(operation.Generated(parent.wrapped)) or modified[0] not in members:
            raise ValueError("ellipse loft conversion has no unique actual Modified descendant")
        child = members[modified[0]]
        if (child in mapped.values() or child.ShapeType() != parent.ShapeType()
                or child.wrapped.TShape() in original_tshapes
                or child.wrapped.Orientation() != parent.wrapped.Orientation()
                or not child.wrapped.Location().IsEqual(parent.wrapped.Location())):
            raise ValueError("ellipse loft conversion has unsafe native descendants")
        if parent.ShapeType() == "Vertex":
            if parent.Center().toTuple() != child.Center().toTuple():
                raise ValueError("ellipse loft conversion changed its source vertex")
        else:
            location = TopLoc_Location()
            original_curve = BRep_Tool.Curve_s(parent.wrapped, location, 0.0, 0.0)
            reference = GeomConvert.CurveToBSplineCurve_s(original_curve)
            reference.Transform(location.Transformation())
            if child.geomType() != "BSPLINE" or BRep_Tool.Range_s(parent.wrapped) != BRep_Tool.Range_s(child.wrapped):
                raise ValueError("ellipse loft conversion changed its complete curve")
            curve = BRepAdaptor_Curve(child.wrapped).BSpline()
            if (curve.Degree() != reference.Degree() or curve.NbPoles() != reference.NbPoles()
                    or curve.NbKnots() != reference.NbKnots() or curve.IsPeriodic() != reference.IsPeriodic()
                    or not all(curve.Knot(i) == reference.Knot(i) and curve.Multiplicity(i) == reference.Multiplicity(i)
                               for i in range(1, curve.NbKnots() + 1))
                    or not all(curve.Weight(i) == reference.Weight(i) > 0 for i in range(1, curve.NbPoles() + 1))):
                raise ValueError("ellipse loft conversion changed its exact rational basis")
            # Equal positive weights and basis bound the entire curve by the largest pole displacement.
            if not all(math.isfinite(distance) and distance <= 1e-9
                       for distance in (curve.Pole(i).Distance(reference.Pole(i)) for i in range(1, curve.NbPoles() + 1))):
                raise ValueError("ellipse loft conversion changed its author support")
        mapped[parent] = child
    if set(mapped.values()) != set(members) or any(
            {mapped[item] for item in _native_copy_members(parent, TopAbs_VERTEX)}
            != set(_native_copy_members(child, TopAbs_VERTEX))
            for parent, child in mapped.items() if parent.ShapeType() == "Edge"):
        raise ValueError("ellipse loft conversion changed native incidence")
    return history(converted, [wire], operation), {entity_id: mapped[edge] for entity_id, edge in actual.items()}


def loft(section_edges, locations, feature_id, section_ids, ruled, generation=None, *, shared_profiles=None,
         solver_wires=None, welded_profiles=None):
    if shared_profiles is not None and len(shared_profiles) != len(section_edges):
        raise ValueError("loft profile history does not match its sections")
    if solver_wires is not None and len(solver_wires) != len(section_edges):
        raise ValueError("loft solver wires do not match its sections")
    if welded_profiles is not None and (len(section_edges) < 2 or len(welded_profiles) != len(section_edges)
                                       or not all(welded_profiles) or solver_wires is None
                                       or any(len(edges) != 4 or any(edge.geomType() != "LINE" for edge in edges.values())
                                              for edges in section_edges) or any(shared_profiles or ())):
        raise ValueError("welded loft requires at least two four-LINE solver sections")
    profiles, retained, discarded, vertex_contributors = [], set(), set(), []
    for index, (edges, location) in enumerate(zip(section_edges, locations)):
        contributors = {}
        vertex_contributors.append(contributors)
        if welded_profiles is not None:
            retained.update((section_ids[index], entity_id) for entity_id in edges)
            profiles.append(_loft_profile_wire(edges, location, solver_wire=solver_wires[index],
                                              vertex_contributors=contributors, normalize_trim=len(section_edges) == 2))
        elif shared_profiles is not None and shared_profiles[index]:
            face, actual = _profile_face(edges, location, copy_inputs=True)
            retained.update((section_ids[index], entity_id) for entity_id in actual)
            discarded.update((section_ids[index], entity_id) for entity_id in edges if entity_id not in actual)
            if any(item.ShapeType() != "Edge" for item in actual.values()):
                if face.innerWires():
                    raise ValueError("loft split profile contains inner wires")
                profiles.append((face.outerWire(), actual))
            else:
                profiles.append(_loft_profile_wire(edges, location,
                                                  solver_wire=None if solver_wires is None else solver_wires[index]))
        else:
            retained.update((section_ids[index], entity_id) for entity_id in edges)
            profiles.append(_profile_wire(edges, location))
    # ThruSections approximates conics at fixed Confusion tolerance; full ellipses use native rational curves.
    exact_ellipses = all(_full_ellipse_profile(profile) for profile in profiles)
    if exact_ellipses:
        profiles = [_nurbs_loft_profile(*profile) for profile in profiles]
    operation = BRepOffsetAPI_ThruSections(True, ruled)
    # Immutable mode drops OCCT compatibility vertex history; only exact ellipse curves require it.
    operation.SetMutableInput(not exact_ellipses)
    for wire, _ in profiles:
        operation.AddWire(wire.wrapped)
    operation.Build()
    shape = cq.Shape.cast(operation.Shape())
    sources, contributions, segments, uncertain_vertices = {}, {}, {}, set()
    origin = ["loft", feature_id, section_ids]
    if generation:
        origin.append(generation)

    def seed(target, role, uncertain=False, section_index=None):
        if target.ShapeType() == "Edge" and BRep_Tool.Degenerated_s(target.wrapped):
            return
        previous, was_uncertain = sources.get(target, (frozenset(), False))
        target_origin = origin
        if section_index is not None:
            # Recreating another section must not invalidate this cap or station boundary.
            target_origin = ["loft", feature_id, section_ids[section_index]]
            if generation and any((generation[0], generation[section_index + 1])):
                target_origin.append([generation[0], generation[section_index + 1]])
        sources[target] = (previous | {source_key(*target_origin, *role)}, uncertain or was_uncertain)

    caps = [("start", cq.Shape.cast(operation.FirstShape())), ("end", cq.Shape.cast(operation.LastShape()))]
    for role, cap in caps:
        seed(cap, ["cap", role], section_index=0 if role == "start" else len(profiles) - 1)
    for index, (wire, actual) in enumerate(profiles):
        section_id = section_ids[index]
        for entity_id, edge in ((entity_id, edge) for entity_id, item in actual.items() for edge in item.Edges()):
            faces = {cq.Shape.cast(item) for item in _history_shapes(operation.Generated(edge.wrapped))
                     if cq.Shape.cast(item).ShapeType() == "Face"}
            for face in faces:
                contributions.setdefault(face, set()).add((section_id, entity_id))
            if ruled and index < len(profiles) - 1:
                generated = operation.GeneratedFace(edge.wrapped)
                if not generated.IsNull():
                    face = cq.Shape.cast(generated)
                    segments.setdefault(face, set()).add((section_id, section_ids[index + 1], entity_id))
            seed(edge, ["section", section_id, "entity", entity_id, "boundary"], section_index=index)
            own_caps = [caps[0]] if index == 0 else [caps[1]] if index == len(profiles) - 1 else []
            for _, cap in own_caps:
                for boundary in {item for face in faces for item in face.Edges()} & set(cap.Edges()):
                    seed(boundary, ["section", section_id, "entity", entity_id, "boundary"], section_index=index)
        for vertex, adjacent, role in _author_vertex_roles(wire, actual, section_edges[index], locations[index]):
            for generated in _history_shapes(operation.Generated(vertex.wrapped)):
                target = cq.Shape.cast(generated)
                if target.ShapeType() == "Edge":
                    contributions.setdefault(target, set()).add((section_id, tuple(role)))
                    if len(vertex_contributors[index].get(vertex, ())) > 1:
                        uncertain_vertices.add(target)
                    if ruled and index < len(profiles) - 1:
                        for entity_id in adjacent:
                            for edge in actual[entity_id].Edges():
                                side = operation.GeneratedFace(edge.wrapped)
                                if not side.IsNull() and target in cq.Shape.cast(side).Edges():
                                    segments.setdefault(target, set()).add(
                                        (section_id, section_ids[index + 1], tuple(role)))
    for target, authors in contributions.items():
        roles = segments.get(target, ())
        if roles:
            for role in roles:
                seed(target, ["segment", list(role), sorted(authors)], target in uncertain_vertices)
        else:
            seed(target, ["generated", target.ShapeType(), sorted(authors)], ruled or target in uncertain_vertices)
    shape = attach(shape, sources)
    membranes = {face for face, authors in contributions.items()
                 if face.ShapeType() == "Face" and authors & discarded}
    if membranes:
        if any(contributions[face] & retained for face in membranes):
            raise ValueError("loft membrane has both retained and discarded authors")
        cap_materials = [(cap, _profile_face(section_edges[index], locations[index], copy_inputs=True)[0])
                         for (_, cap), index in zip(caps, (0, len(profiles) - 1))]
        return _loft_boundary(shape, membranes, cap_materials)
    return shape
