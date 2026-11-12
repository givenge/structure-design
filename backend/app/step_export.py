"""Preserve finite welded-loft curves when writing standard STEP."""

from fractions import Fraction
from io import BytesIO
import math

from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_Transform
from OCP.Geom import Geom_BSplineCurve, Geom_BSplineSurface
from OCP.Geom2d import Geom2d_BSplineCurve, Geom2d_Line
from OCP.GeomToStep import GeomToStep_MakeBSplineCurveWithKnots, GeomToStep_MakeBSplineSurfaceWithKnots
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.StepData import StepData_StepWriter
from OCP.StepGeom import StepGeom_BSplineCurveWithKnots, StepGeom_BSplineSurfaceWithKnots, StepGeom_HArray1OfTrimmingSelect, StepGeom_Line, StepGeom_Pcurve, StepGeom_Plane, StepGeom_SurfaceCurve, StepGeom_TrimmedCurve, StepGeom_TrimmingSelect, StepGeom_tpParameter
from OCP.StepRepr import StepRepr_HArray1OfRepresentationItem
from OCP.StepShape import StepShape_ConnectedFaceSet, StepShape_EdgeLoop, StepShape_HArray1OfOrientedEdge
from OCP.TColgp import TColgp_Array1OfPnt, TColgp_Array1OfPnt2d, TColgp_Array2OfPnt
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal, TColStd_HArray1OfReal
from OCP.TopExp import TopExp
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Compound, TopoDS_Iterator
from OCP.gp import gp_Pnt, gp_Pnt2d

from . import topology
from .step_chart import _step_value, _unit_surface_error, cubic_chart, finite_station_trim, smooth_chart


def native_history_available():
    return callable(getattr(topology._native_offset_history, "step_entity_ids", None))


def _endpoint_errors(edge):
    curve = BRepAdaptor_Curve(edge.wrapped)
    return [BRep_Tool.Pnt_s(vertex).Distance(curve.Value(parameter))
            for vertex, parameter in zip((TopExp.FirstVertex_s(edge.wrapped), TopExp.LastVertex_s(edge.wrapped)),
                                         BRep_Tool.Range_s(edge.wrapped))]


def _curve_basis(curve):
    return (curve.Degree(), curve.IsPeriodic(), curve.IsRational(),
            tuple(curve.Pole(i).Coord() for i in range(1, curve.NbPoles() + 1)),
            tuple(curve.Weight(i) for i in range(1, curve.NbPoles() + 1)),
            tuple(curve.Knot(i) for i in range(1, curve.NbKnots() + 1)),
            tuple(curve.Multiplicity(i) for i in range(1, curve.NbKnots() + 1)))


def _iso_parameter(edge, face):
    first, last = BRep_Tool.Range_s(edge.wrapped, face.wrapped)
    if (first, last) != BRep_Tool.Range_s(edge.wrapped):
        raise ValueError("STEP loft PCurve trim differs from its 3D trim")
    surface = BRepAdaptor_Surface(face.wrapped).BSpline()
    if (surface.UDegree() != 1 or surface.VDegree() not in (1, 2, 3)
            or surface.IsUPeriodic() or surface.IsVPeriodic()
            or ((surface.IsURational() or surface.IsVRational()) and surface.VDegree() != 3)
            or surface.NbUKnots() != 2 or surface.NbVKnots() != 2
            or [surface.UMultiplicity(i) for i in (1, 2)] != [2, 2]
            or [surface.VMultiplicity(i) for i in (1, 2)] != [surface.VDegree() + 1] * 2):
        raise ValueError("STEP loft surface is outside the finite polynomial family")
    if surface.IsURational() or surface.IsVRational():
        _unit_surface_error([[list(map(Fraction, surface.Pole(i, j).Coord())) for j in range(1, 5)] for i in (1, 2)],
                            [[Fraction(surface.Weight(i, j)) for j in range(1, 5)] for i in (1, 2)])
    curve = BRep_Tool.CurveOnSurface_s(edge.wrapped, face.wrapped, 0., 0.)
    if isinstance(curve, Geom2d_Line):
        if curve.Direction().Coord() != (0., 1.):
            raise ValueError("STEP loft trajectory is not a V iso")
        point = curve.Location()
        if point.Y() != 0:
            raise ValueError("STEP loft trajectory has a translated V parameter")
        return point.X()
    if (not isinstance(curve, Geom2d_BSplineCurve) or curve.Degree() != 1 or curve.IsRational()
            or curve.IsPeriodic() or curve.NbPoles() != 2 or curve.NbKnots() != 2
            or [curve.Multiplicity(i) for i in (1, 2)] != [2, 2]
            or (curve.Knot(1), curve.Knot(2)) != (first, last)):
        raise ValueError("STEP loft trajectory has an unsupported PCurve")
    points = [curve.Pole(i) for i in (1, 2)]
    if points[0].X() != points[1].X():
        raise ValueError("STEP loft trajectory is not a constant U iso")
    # A reader may regenerate its second iso PCurve; bound the complete affine parameter error.
    error = max(abs(Fraction(p.Y()) - Fraction(t)) for p, t in zip(points, (first, last)))
    derivative = max(sum(abs(Fraction(a) - Fraction(b)) for a, b in zip(
        surface.Pole(i, j).Coord(), surface.Pole(i, j + 1).Coord()))
        for i in range(1, surface.NbUPoles() + 1) for j in range(1, surface.NbVPoles()))
    derivative *= Fraction(surface.VDegree()) / (Fraction(surface.VKnot(surface.NbVKnots())) - Fraction(surface.VKnot(1)))
    if error * derivative > 1e-12:
        raise ValueError("STEP loft iso PCurve differs from its original parameterization")
    return points[0].X()


def native_plan(shape, *, real_format=None):
    """Check the complete native repair family without transferring or changing a shape."""
    edges, faces = shape.Edges(), shape.Faces()
    incidence = {edge: [] for edge in edges}
    for face in faces:
        for edge in face.Edges():
            incidence[edge].append(face)
    errors = {edge: _endpoint_errors(edge) for edge in edges}
    if any(not all(math.isfinite(error) for error in values) for values in errors.values()):
        raise ValueError("STEP loft has non-finite endpoint errors")
    offenders = {edge for edge, values in errors.items() if max(values) > 1e-9}
    plan = {"members": [*shape.Vertices(), *edges, *faces], "direct": [], "shifts": {}, "finite": {}, "bare": set(), "charts": {}, "trims": {}}
    if not offenders:
        return plan
    if not native_history_available():
        raise ValueError("STEP loft requires the fixed native writer history module")
    if any(isinstance(BRep_Tool.CurveOnSurface_s(edge.wrapped, face.wrapped, 0., 0.), Geom2d_BSplineCurve)
           and BRep_Tool.CurveOnSurface_s(edge.wrapped, face.wrapped, 0., 0.).Degree() in (4, 6, 9, 10, 11)
           for edge in offenders for face in incidence[edge]):
        return _smooth_plan(shape, plan, incidence, errors, offenders, real_format)
    targets = {edge for edge in offenders if edge.geomType() == "BSPLINE"}
    if not targets:
        raise ValueError("STEP loft has unsupported non-coincident endpoints")
    for edge in edges:
        if edge not in targets:
            continue
        adjacent = incidence[edge]
        if len(adjacent) != 2 or any(face.geomType() != "BSPLINE" for face in adjacent):
            raise ValueError("STEP loft trajectory must have two polynomial surfaces")
        curve = BRepAdaptor_Curve(edge.wrapped).BSpline()
        first, last = BRep_Tool.Range_s(edge.wrapped)
        if (not all(map(math.isfinite, (first, last))) or first >= last or curve.IsPeriodic() or curve.IsRational()
                or curve.Degree() not in (1, 2, 3) or curve.NbKnots() != 2
                or (curve.Knot(1), curve.Knot(2)) != (first, last)
                or [curve.Multiplicity(i) for i in (1, 2)] != [curve.Degree() + 1] * 2):
            raise ValueError("STEP loft trajectory is outside the finite spline family")
        parameters = {face: _iso_parameter(edge, face) for face in adjacent}
        if _curve_basis(BRepAdaptor_Surface(adjacent[0].wrapped).BSpline().UIso(parameters[adjacent[0]])) != _curve_basis(curve):
            raise ValueError("STEP loft first attached face does not preserve its original 3D curve")
        plan["direct"].append((edge, adjacent, (first, last)))
        for face, parameter in parameters.items():
            if face in plan["shifts"] and plan["shifts"][face] != parameter:
                raise ValueError("STEP loft has conflicting iso chart translations")
            plan["shifts"][face] = parameter
            boundary = face.outerWire().Edges()
            surface = BRepAdaptor_Surface(face.wrapped).BSpline()
            limits = [surface.UKnot(i) for i in (1, 2)]
            if face.innerWires() or len(boundary) != 4 or edge not in boundary or parameter not in limits:
                raise ValueError("STEP loft trajectory is not on a rectangular outer wire")
            opposite = limits[1 - limits.index(parameter)]
            safe = []
            for candidate in boundary:
                if (candidate in targets or candidate.geomType() != "BSPLINE"
                        or max(errors[candidate]) > 1e-12 or BRep_Tool.Range_s(candidate.wrapped) != (first, last)):
                    continue
                if (_iso_parameter(candidate, face) == opposite and _curve_basis(surface.UIso(opposite))
                        == _curve_basis(BRepAdaptor_Curve(candidate.wrapped).BSpline())):
                    safe.append(candidate)
            if len(safe) != 1:
                raise ValueError("STEP loft has no unique exact opposite trajectory")
            plan["bare"].add(safe[0])
    chart_curves, chart_surfaces = {}, {}
    for face, shift in plan["shifts"].items():
        surface = BRepAdaptor_Surface(face.wrapped).BSpline()
        original_surface = BRep_Tool.Surface_s(face.wrapped)
        if original_surface in chart_surfaces and chart_surfaces[original_surface] != shift:
            raise ValueError("STEP loft shares a surface across conflicting charts")
        chart_surfaces[original_surface] = shift
        coordinates = [surface.UKnot(i) for i in range(1, surface.NbUKnots() + 1)]
        for edge in face.Edges():
            interval = BRep_Tool.Range_s(edge.wrapped)
            if BRep_Tool.Range_s(edge.wrapped, face.wrapped) != interval:
                raise ValueError("STEP loft incident PCurve trim differs from its 3D trim")
            pcurve = BRep_Tool.CurveOnSurface_s(edge.wrapped, face.wrapped, 0., 0.)
            if pcurve in chart_curves and chart_curves[pcurve] != shift:
                raise ValueError("STEP loft shares a PCurve across conflicting charts")
            chart_curves[pcurve] = shift
            if isinstance(pcurve, Geom2d_Line):
                coordinates.append(pcurve.Location().X())
            elif (isinstance(pcurve, Geom2d_BSplineCurve) and pcurve.Degree() == 1
                  and not pcurve.IsPeriodic() and not pcurve.IsRational()
                  and pcurve.NbPoles() == pcurve.NbKnots() == 2
                  and [pcurve.Multiplicity(i) for i in (1, 2)] == [2, 2]
                  and (pcurve.Knot(1), pcurve.Knot(2)) == interval):
                coordinates.extend(pcurve.Pole(i).X() for i in (1, 2))
            else:
                raise ValueError("STEP loft chart contains an unsupported native PCurve")
            if edge.geomType() == "LINE":
                curve = BRepAdaptor_Curve(edge.wrapped)
                if not all(map(math.isfinite, interval)) or interval[0] >= interval[1]:
                    raise ValueError("STEP loft station has an invalid finite range")
                vertices = (TopExp.FirstVertex_s(edge.wrapped), TopExp.LastVertex_s(edge.wrapped))
                tangent = curve.Line().Direction().Coord()
                errors_on_tangent = [sum((a - b) * d for a, b, d in zip(BRep_Tool.Pnt_s(vertex).Coord(),
                                     curve.Value(t).Coord(), tangent)) for vertex, t in zip(vertices, interval)]
                if max(map(abs, errors_on_tangent)) > 1e-12:
                    plan["finite"][edge] = ([curve.Value(t).Coord() for t in interval], interval)
        if any(not math.isfinite(value) or Fraction(value) - Fraction(shift) != Fraction(value - shift)
               for value in coordinates):
            raise ValueError("STEP loft native chart translation loses precision")
    supported_lines = {edge for face in plan["shifts"] for edge in face.Edges() if edge.geomType() == "LINE"}
    if not offenders <= targets | supported_lines:
        raise ValueError("STEP loft contains unsupported non-coincident edges")
    return plan


def _smooth_plan(shape, plan, incidence, errors, offenders, real_format=None):
    targets = [edge for edge in offenders if edge.geomType() == "BSPLINE"
               and BRepAdaptor_Curve(edge.wrapped).Degree() in (2, 3)]
    if len(targets) != 1:
        raise ValueError("STEP smooth loft requires one finite quadratic or cubic trajectory")
    edge = targets[0]
    adjacent = incidence[edge]
    if len(adjacent) != 2 or any(face.geomType() != "BSPLINE" for face in adjacent):
        raise ValueError("STEP smooth loft requires two polynomial surfaces")
    interval = BRep_Tool.Range_s(edge.wrapped)
    curve = BRepAdaptor_Curve(edge.wrapped).BSpline()
    if (interval != (0., 1.) or curve.IsPeriodic() or (curve.IsRational() and curve.Degree() != 3) or curve.NbKnots() != 2
            or (curve.Knot(1), curve.Knot(2)) != interval
            or [curve.Multiplicity(i) for i in (1, 2)] != [curve.Degree() + 1] * 2):
        raise ValueError("STEP smooth loft requires the original finite quadratic or cubic basis")
    first_parameter = _iso_parameter(edge, adjacent[0])
    first_surface = BRepAdaptor_Surface(adjacent[0].wrapped).BSpline()
    if _curve_basis(first_surface.UIso(first_parameter)) != _curve_basis(curve):
        raise ValueError("STEP smooth loft first surface does not preserve its original curve")
    second = adjacent[1]
    if not second.wrapped.Location().IsIdentity() or BRep_Tool.Range_s(edge.wrapped, second.wrapped) != interval:
        raise ValueError("STEP smooth chart requires identity location and original literal trim")
    surface = BRep_Tool.Surface_s(second.wrapped)
    pc = BRep_Tool.CurveOnSurface_s(edge.wrapped, second.wrapped, 0., 0.)
    if not isinstance(pc, Geom2d_BSplineCurve):
        raise ValueError("STEP smooth loft requires its original high-degree PCurve")
    boundary = pc.Pole(1).X()
    chart = (cubic_chart if curve.Degree() == 3 else smooth_chart)(surface, pc, *interval, boundary, real_format=real_format)
    parameters = {adjacent[0]: first_parameter, second: boundary}
    for face, parameter in parameters.items():
        support = BRepAdaptor_Surface(face.wrapped).BSpline()
        if (not face.wrapped.Location().IsIdentity() or (support.UDegree(), support.VDegree()) != (1, curve.Degree())
                or (support.VKnot(1), support.VKnot(2)) != interval):
            raise ValueError("STEP smooth loft requires identity finite trajectory surfaces")
        boundary_edges = face.outerWire().Edges()
        limits = [support.UKnot(i) for i in (1, 2)]
        if face.innerWires() or len(boundary_edges) != 4 or edge not in boundary_edges or parameter not in limits:
            raise ValueError("STEP smooth trajectory must bound a rectangular outer wire")
        opposite = limits[1 - limits.index(parameter)]
        trajectories = [item for item in boundary_edges if item != edge and item.geomType() == "BSPLINE"
                        and BRepAdaptor_Curve(item.wrapped).Degree() == curve.Degree()]
        if (len(trajectories) != 1 or max(errors[trajectories[0]]) > 1e-12
                or _iso_parameter(trajectories[0], face) != opposite
                or _curve_basis(support.UIso(opposite)) != _curve_basis(BRepAdaptor_Curve(trajectories[0].wrapped).BSpline())):
            raise ValueError("STEP smooth loft has no unique exact opposite trajectory")
        stations = [item for item in boundary_edges if item not in [edge, *trajectories]]
        if len(stations) != 2:
            raise ValueError("STEP smooth loft requires two finite stations")
        for station in stations:
            if station.geomType() != "BSPLINE" or BRepAdaptor_Curve(station.wrapped).Degree() != 1:
                raise ValueError("STEP smooth loft has an unsupported station")
            trim = BRep_Tool.Range_s(station.wrapped)
            if BRep_Tool.Range_s(station.wrapped, face.wrapped) != trim:
                raise ValueError("STEP smooth station PCurve trim changed")
            station_pc = BRep_Tool.CurveOnSurface_s(station.wrapped, face.wrapped, 0., 0.)
            if not isinstance(station_pc, Geom2d_Line):
                raise ValueError("STEP smooth station must preserve its exact horizontal PCurve")
            start, end = [station_pc.Value(t) for t in trim]
            if start.Y() != end.Y() or start.Y() not in (0., 1.):
                raise ValueError("STEP smooth station is not on the V boundary")
        bare_station = next(item for item in shape.Edges() if item in stations)
        plan["bare"].add(bare_station)
        if real_format == "bounded-17" and max(errors[bare_station]) > 1e-9:
            station_curve = BRepAdaptor_Curve(bare_station.wrapped).BSpline()
            poles = [list(map(Fraction, station_curve.Pole(i).Coord())) for i in (1, 2)]
            direction = [b - a for a, b in zip(*poles)]
            norm = sum(value * value for value in direction)
            points = [BRep_Tool.Pnt_s(endpoint(bare_station.wrapped)).Coord()
                      for endpoint in (TopExp.FirstVertex_s, TopExp.LastVertex_s)]
            near_boundary = any(error > 1e-9 and abs(sum((Fraction(q) - p) * d for q, p, d in zip(point, pole, direction)))
                                <= norm / 2**41 for point, pole, error in zip(points, poles, errors[bare_station]))
            if near_boundary:
                plan["trims"][bare_station] = finite_station_trim(station_curve, *BRep_Tool.Range_s(bare_station.wrapped),
                                                                real_format=real_format)
        plan["shifts"][face] = parameter
        if face == second:
            plan["charts"][face] = (chart, trajectories[0])
    if not offenders <= {edge, *(item for face in adjacent for item in face.Edges())}:
        raise ValueError("STEP smooth loft has other unsupported endpoint discrepancies")
    plan["direct"].append((edge, adjacent, interval))
    return plan


def _finite_line(points, interval):
    dimension = len(points[0])
    poles = TColgp_Array1OfPnt(1, 2) if dimension == 3 else TColgp_Array1OfPnt2d(1, 2)
    knots, multiplicities = TColStd_Array1OfReal(1, 2), TColStd_Array1OfInteger(1, 2)
    for i, (point, parameter) in enumerate(zip(points, interval), 1):
        poles.SetValue(i, gp_Pnt(*point) if dimension == 3 else gp_Pnt2d(*point))
        knots.SetValue(i, parameter)
        multiplicities.SetValue(i, 2)
    curve_type = Geom_BSplineCurve if dimension == 3 else Geom2d_BSplineCurve
    return GeomToStep_MakeBSplineCurveWithKnots(curve_type(poles, knots, multiplicities, 1, False)).Value()


def _real_array(values):
    result = TColStd_HArray1OfReal(1, len(values))
    for i, value in enumerate(values, 1):
        result.SetValue(i, value)
    return result


def _spline_array(values, integer=False):
    result = (TColStd_Array1OfInteger if integer else TColStd_Array1OfReal)(1, len(values))
    for i, value in enumerate(values, 1):
        result.SetValue(i, value)
    return result


def _set_pcurve(pcurve, curve, model):
    items = StepRepr_HArray1OfRepresentationItem(1, 1)
    items.SetValue(1, curve)
    pcurve.ReferenceToCurve().SetItems(items)
    model.AddWithRefs(curve)


def _write_chart(face, opposite, chart, inventory, model):
    old_surface = face.FaceGeometry()
    pcurves = [opposite.EdgeGeometry().AssociatedGeometryValue(i).Pcurve()
               for i in range(1, opposite.EdgeGeometry().NbAssociatedGeometry() + 1)]
    matching = [pc for pc in pcurves if pc is not None and pc.BasisSurface() is old_surface]
    if len(matching) != 1:
        raise ValueError("STEP smooth chart has no unique opposite PCurve")
    poles = chart["surface_poles"]
    net = TColgp_Array2OfPnt(1, len(poles), 1, len(poles[0]))
    for i, row in enumerate(poles, 1):
        for j, point in enumerate(row, 1):
            net.SetValue(i, j, gp_Pnt(*point))
    u_degree, v_degree = chart["surface_degrees"]
    surface = GeomToStep_MakeBSplineSurfaceWithKnots(Geom_BSplineSurface(
        net, _spline_array(chart["u_knots"]), _spline_array(chart["v_knots"]),
        _spline_array([u_degree + 1] * 2, True),
        _spline_array([v_degree + 1, *([v_degree] * (len(chart["v_knots"]) - 2)), v_degree + 1], True),
        u_degree, v_degree, False, False)).Value()
    face.SetFaceGeometry(surface)
    for pc in inventory:
        if isinstance(pc, StepGeom_Pcurve) and pc.BasisSurface() is old_surface:
            pc.SetBasisSurface(surface)
    model.AddWithRefs(surface)
    points = chart["opposite_poles"]
    net = TColgp_Array1OfPnt2d(1, len(points))
    for i, point in enumerate(points, 1):
        net.SetValue(i, gp_Pnt2d(*point))
    inverse = GeomToStep_MakeBSplineCurveWithKnots(Geom2d_BSplineCurve(
        net, _spline_array(chart["opposite_knots"]),
        _spline_array([chart["opposite_degree"] + 1, *([chart["opposite_degree"]] * (len(chart["opposite_knots"]) - 2)),
                       chart["opposite_degree"] + 1], True),
        chart["opposite_degree"], False)).Value()
    _set_pcurve(matching[0], inverse, model)


def _rotate_direct_loops(faces):
    for face in faces:
        for index in range(1, face.NbBounds() + 1):
            loop = face.BoundsValue(index).Bound()
            if not isinstance(loop, StepShape_EdgeLoop):
                raise ValueError("STEP loft bound is not an edge loop")
            edges = [loop.EdgeListValue(i) for i in range(1, loop.NbEdgeList() + 1)]
            direct = [i for i, edge in enumerate(edges) if isinstance(edge.EdgeElement().EdgeGeometry(), StepGeom_Pcurve)]
            if len(direct) > 1:
                raise ValueError("STEP loft loop has multiple direct PCurves")
            if direct:
                edges = edges[direct[0]:] + edges[:direct[0]]
                values = StepShape_HArray1OfOrientedEdge(1, len(edges))
                for i, edge in enumerate(edges, 1):
                    values.SetValue(i, edge)
                loop.SetEdgeList(values)
            # The fixed reader carries hasPcurve across loop edges; a bare curve clears it.
            has_pcurve, compute_pcurve = True, False
            for edge in edges:
                geometry = edge.EdgeElement().EdgeGeometry()
                if isinstance(geometry, StepGeom_Pcurve):
                    if not has_pcurve:
                        raise ValueError("STEP direct PCurve would be discarded by the fixed reader")
                else:
                    has_pcurve = isinstance(geometry, StepGeom_SurfaceCurve) and not isinstance(face.FaceGeometry(), StepGeom_Plane)
                    if has_pcurve:
                        pcurves = [geometry.AssociatedGeometryValue(i).Pcurve()
                                   for i in range(1, geometry.NbAssociatedGeometry() + 1)]
                        has_pcurve = any(pc is not None and pc.BasisSurface() is face.FaceGeometry() for pc in pcurves)
                    compute_pcurve |= not has_pcurve
            if direct and not compute_pcurve:
                raise ValueError("STEP smooth loop would project its preserved original curves")


def _translate_chart(surface, shift, inventory):
    if not shift:
        return
    knotted = surface.BSplineSurfaceWithKnots() if hasattr(surface, "BSplineSurfaceWithKnots") else surface
    if (not isinstance(knotted, StepGeom_BSplineSurfaceWithKnots) or knotted.UDegree() != 1
            or knotted.VDegree() not in (1, 2, 3) or knotted.NbUKnots() != 2 or knotted.NbVKnots() != 2):
        raise ValueError("STEP loft has an unsupported iso surface")
    knots = [knotted.UKnotsValue(i) for i in (1, 2)]
    shifted = [value - shift for value in knots]
    if any(Fraction(a) - Fraction(shift) != Fraction(b) for a, b in zip(knots, shifted)):
        raise ValueError("STEP loft chart translation loses precision")
    points = set()
    for pcurve in inventory:
        if not isinstance(pcurve, StepGeom_Pcurve) or pcurve.BasisSurface() is not surface:
            continue
        representation = pcurve.ReferenceToCurve()
        if representation.NbItems() != 1:
            raise ValueError("STEP loft PCurve must have one curve")
        curve = representation.ItemsValue(1)
        if isinstance(curve, StepGeom_Line):
            points.add(curve.Pnt())
        elif isinstance(curve, StepGeom_BSplineCurveWithKnots):
            points.update(curve.ControlPointsListValue(i) for i in range(1, curve.NbControlPointsList() + 1))
        else:
            raise ValueError("STEP loft chart contains an unsupported PCurve")
    changes = []
    for pcurve in inventory:
        if not isinstance(pcurve, StepGeom_Pcurve) or pcurve.BasisSurface() is surface:
            continue
        for i in range(1, pcurve.ReferenceToCurve().NbItems() + 1):
            curve = pcurve.ReferenceToCurve().ItemsValue(i)
            used = ({curve.Pnt()} if isinstance(curve, StepGeom_Line) else
                    {curve.ControlPointsListValue(j) for j in range(1, curve.NbControlPointsList() + 1)}
                    if isinstance(curve, StepGeom_BSplineCurveWithKnots) else set())
            if points & used:
                raise ValueError("STEP loft UV point is shared across different surfaces")
    for point in points:
        if point.NbCoordinates() != 2:
            raise ValueError("STEP loft chart contains a non-2D point")
        u, v = point.CoordinatesValue(1), point.CoordinatesValue(2)
        translated = u - shift
        if Fraction(u) - Fraction(shift) != Fraction(translated):
            raise ValueError("STEP loft PCurve translation loses precision")
        changes.append((point, [translated, v]))
    knotted.SetUKnots(_real_array(shifted))
    for point, coordinates in changes:
        point.Init2D(point.Name(), *coordinates)


def _preserve_loft(writer, plans, entities):
    model = writer.Model()
    inventory = [model.Value(i) for i in range(1, model.NbEntities() + 1)]
    shell_faces = [[shell.CfsFacesValue(i) for i in range(1, shell.NbCfsFaces() + 1)]
                   for shell in inventory if isinstance(shell, StepShape_ConnectedFaceSet)]
    shifts, direct, finite_edges, bare, trims = {}, [], {}, set(), {}
    for plan in plans:
        for face, shift in plan["shifts"].items():
            surface = entities[face].FaceGeometry()
            if surface in shifts and shifts[surface] != shift:
                raise ValueError("STEP loft has conflicting writer surface translations")
            shifts[surface] = shift
        for edge, adjacent, interval in plan["direct"]:
            expected = [entities[face] for face in adjacent]
            occurrences = [[face for face in faces if any(face is candidate for candidate in expected)]
                           for faces in shell_faces]
            occurrences = [faces for faces in occurrences if faces]
            if (len(occurrences) != 1 or len(occurrences[0]) != 2
                    or any(a is not b for a, b in zip(occurrences[0], expected))):
                raise ValueError("STEP loft writer changed its first attached face")
            geometry = entities[edge].EdgeGeometry()
            if not isinstance(geometry, StepGeom_SurfaceCurve):
                raise ValueError("STEP loft trajectory has no surface-curve representation")
            pcurves = [geometry.AssociatedGeometryValue(i).Pcurve()
                       for i in range(1, geometry.NbAssociatedGeometry() + 1)]
            matching = [pcurve for pcurve in pcurves if pcurve is not None
                        and pcurve.BasisSurface() is expected[0].FaceGeometry()]
            if len(matching) != 1:
                raise ValueError("STEP loft trajectory has no unique exact PCurve")
            direct.append((entities[edge], matching[0], interval))
        finite_edges.update(plan["finite"])
        bare.update(plan["bare"])
        trims.update(plan.get("trims", {}))
    for surface, shift in shifts.items():
        _translate_chart(surface, shift, inventory)
    for plan in plans:
        for face, (chart, opposite) in plan["charts"].items():
            _write_chart(entities[face], entities[opposite], chart, inventory, model)
    for edge, (points, interval) in finite_edges.items():
        geometry = entities[edge].EdgeGeometry()
        if not isinstance(geometry, StepGeom_SurfaceCurve):
            raise ValueError("STEP loft station has no surface-curve representation")
        if isinstance(geometry.Curve3d(), StepGeom_BSplineCurveWithKnots):
            continue
        finite = _finite_line(points, interval)
        geometry.SetCurve3d(finite)
        model.AddWithRefs(finite)
    for entity, pcurve, interval in direct:
        finite = _finite_line([(0., interval[0]), (0., interval[1])], interval)
        _set_pcurve(pcurve, finite, model)
        entity.SetEdgeGeometry(pcurve)
    for edge in bare:
        entity = entities[edge]
        geometry = entity.EdgeGeometry()
        if not isinstance(geometry, StepGeom_SurfaceCurve):
            raise ValueError("STEP loft opposite trajectory has no surface curve")
        curve = geometry.Curve3d()
        if edge in trims:
            chart = trims[edge]
            basis = _finite_line(chart["poles"], chart["knots"])
            parameters = []
            for value in chart["interval"]:
                select = StepGeom_TrimmingSelect()
                select.SetParameterValue(value)
                values = StepGeom_HArray1OfTrimmingSelect(1, 1)
                values.SetValue(1, select)
                parameters.append(values)
            # Preserve literal bounds when the reader projects an oblique, offset endpoint.
            curve = StepGeom_TrimmedCurve()
            curve.Init(basis.Name(), basis, *parameters, True, StepGeom_tpParameter)
            model.AddWithRefs(curve)
        entity.SetEdgeGeometry(curve)
    if any(plan["charts"] for plan in plans):
        _rotate_direct_loops({entities[face] for plan in plans for _, adjacent, _ in plan["direct"] for face in adjacent})
    writer.WS().ComputeGraph(True)


def _bake_compound_locations(shape, members):
    compound_input = shape.ShapeType() == "Compound"
    if not compound_input and shape.wrapped.Location().IsIdentity():
        return shape, members
    inputs, children, changed, restored = [], [], {}, []
    if compound_input:
        iterator = TopoDS_Iterator(shape.wrapped)
        while iterator.More():
            inputs.append(shape.cast(iterator.Value()))
            iterator.Next()
    else:
        inputs.append(shape)
    for child in inputs:
        location = child.wrapped.Location()
        if not location.IsIdentity():
            local = child.cast(child.wrapped.Located(TopLoc_Location()))
            operation = BRepBuilderAPI_Transform(local.wrapped, location.Transformation(), True)
            transformed = child.cast(operation.Shape())
            actual = [transformed, *transformed.Vertices(), *transformed.Edges(), *transformed.Faces()]
            local_members = [local, *local.Vertices(), *local.Edges(), *local.Faces()]
            for member in dict.fromkeys([child, *child.Vertices(), *child.Edges(), *child.Faces()]):
                source = member.wrapped.Moved(location.Inverted())
                value = operation.ModifiedShape(source)
                if (member in changed or value.IsNull() or value.IsSame(source)
                        or value.ShapeType() != source.ShapeType()
                        or sum(item.wrapped.IsSame(source) for item in local_members) != 1
                        or sum(item.wrapped.IsSame(value) for item in actual) != 1):
                    raise ValueError("STEP placed child has no unique formal transform member")
                if member.ShapeType() == "Vertex":
                    vertex = member.cast(value).wrapped
                    original, actual_point = BRep_Tool.Pnt_s(member.wrapped), BRep_Tool.Pnt_s(vertex)
                    if original.Coord() != actual_point.Coord():
                        scale = max(1., *(abs(coordinate) for coordinate in [*original.Coord(), *actual_point.Coord()]))
                        tolerance = BRep_Tool.Tolerance_s(vertex)
                        if (original.Distance(actual_point) > min(1e-9, 32 * math.ulp(scale))
                                or tolerance != BRep_Tool.Tolerance_s(member.wrapped)):
                            raise ValueError("STEP placed child changes its world vertex")
                        restored.append({"original": original.Coord(), "transformed": actual_point.Coord(),
                                         "distance_mm": original.Distance(actual_point), "tolerance_mm": tolerance})
                        BRep_Builder().UpdateVertex(vertex, original, tolerance)
                        if BRep_Tool.Pnt_s(vertex).Coord() != original.Coord() or BRep_Tool.Tolerance_s(vertex) != tolerance:
                            raise ValueError("STEP placed child cannot preserve its exact world vertex")
                changed[member] = value
            child = transformed
        children.append(child.wrapped)
    if not changed:
        return shape, members
    compound, builder = TopoDS_Compound(), BRep_Builder()
    builder.MakeCompound(compound)
    for child in children:
        builder.Add(compound, child)
    result = shape.cast(compound if compound_input else children[0])
    original = [*shape.Vertices(), *shape.Edges(), *shape.Faces()]
    actual = [*result.Vertices(), *result.Edges(), *result.Faces()]
    remapped = [changed.get(member, member.wrapped) for member in original]
    if (len(actual) != len(original) or len({item for item in remapped}) != len(original)
            or any(sum(item.wrapped.IsSame(value) for item in actual) != 1 for value in remapped)):
        raise ValueError("STEP placed compound changes its complete member ownership")
    result._step_world_vertex_updates = restored
    return result, [changed.get(shape.cast(member), member) for member in members]


def _write_baked_step(writer, path):
    output, serializer = BytesIO(), StepData_StepWriter(writer.Model())
    # OCCT Send(real) has a 24-byte buffer, including NUL.
    serializer.FloatWriter().SetFormat("%.15E")
    serializer.FloatWriter().SetFormatForRange("%.16E", 1e-99, 1e99)
    serializer.SendModel(writer.WS().Protocol())
    if not serializer.Print(output):
        raise ValueError("STEP writer failed")
    with open(path, "wb") as stream:
        stream.write(output.getvalue())


def write_step(shape, path, *, required_parts=()):
    required_parts = list(required_parts)
    original_members = [*shape.Vertices(), *shape.Edges(), *shape.Faces()]
    declared = list(dict.fromkeys(member for part in required_parts
                                 for member in [*part.Vertices(), *part.Edges(), *part.Faces()]))
    for member in declared:
        if sum(item.wrapped.IsSame(member.wrapped) for item in original_members) != 1:
            raise ValueError("STEP loft requirement is not a unique member of the exported shape")
    # OCCT's transfer processor changes native Face flags; isolate it with a formal copy.
    operation = BRepBuilderAPI_Copy(shape.wrapped, True, False)
    copied = shape.cast(operation.Shape())
    if not required_parts:
        if copied.exportStep(str(path)) != IFSelect_RetDone:
            raise ValueError("STEP writer failed")
        return
    copied_members = [*copied.Vertices(), *copied.Edges(), *copied.Faces()]
    mapped = []
    for member in declared:
        value = operation.ModifiedShape(member.wrapped)
        if (value.IsNull() or value.IsSame(member.wrapped) or value.ShapeType() != member.wrapped.ShapeType()
                or sum(item.wrapped.IsSame(value) for item in copied_members) != 1):
            raise ValueError("STEP loft has no unique formal copy member")
        mapped.append(value)
    roots = [operation.ModifiedShape(part.wrapped) for part in required_parts]
    for part, root in zip(required_parts, roots):
        if root.IsNull() or root.IsSame(part.wrapped) or root.ShapeType() != part.wrapped.ShapeType():
            raise ValueError("STEP loft has no unique formal copy root")
    # Compound transfer drops located child Edge/Face mappers; bake their poses through formal history.
    original_copy = copied
    copied, transformed = _bake_compound_locations(copied, [*mapped, *roots])
    mapped, roots = transformed[:len(mapped)], transformed[len(mapped):]
    copied_members = [*copied.Vertices(), *copied.Edges(), *copied.Faces()]
    if (len(set(mapped)) != len(declared)
            or any(sum(item.wrapped.IsSame(value) for item in copied_members) != 1 for value in mapped)):
        raise ValueError("STEP loft loses its formal world members")
    correspondence = dict(zip(declared, map(shape.cast, mapped)))
    for part, root in zip(required_parts, roots):
        expected = {correspondence[member] for member in [*part.Vertices(), *part.Edges(), *part.Faces()]}
        actual = shape.cast(root)
        if expected != set([*actual.Vertices(), *actual.Edges(), *actual.Faces()]):
            raise ValueError("STEP loft loses its formal world root")
    real_format = "bounded-17" if copied is not original_copy else None
    if real_format is None:
        for member in declared:
            if member.ShapeType() == "Vertex" and any(
                    _step_value(value)[0] != Fraction(value) for value in BRep_Tool.Pnt_s(member.wrapped).Coord()):
                real_format = "bounded-17"
                break
    requirements = [native_plan(shape.cast(root), real_format=real_format) for root in roots]
    plans = [plan for plan in requirements if plan["direct"]]
    if not plans and real_format is None:
        if copied.exportStep(str(path)) != IFSelect_RetDone:
            raise ValueError("STEP writer failed")
        return
    members = list(dict.fromkeys(member for plan in requirements for member in plan["members"]))
    writer = STEPControl_Writer()
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)
    Interface_Static.SetIVal_s("write.precision.mode", 0)
    Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    writer.SetTolerance(max(BRep_Tool.Tolerance_s(member.wrapped) for member in copied_members))
    if writer.Transfer(copied.wrapped, STEPControl_AsIs) != IFSelect_RetDone:
        raise ValueError("STEP transfer failed")
    indices = topology._native_offset_history.step_entity_ids(writer, [member.wrapped for member in members])
    if len(indices) != len(members) or len(set(indices)) != len(members):
        raise ValueError("STEP loft writer history is not complete and unique")
    entities = {member: writer.Model().Value(index) for member, index in zip(members, indices)}
    _preserve_loft(writer, plans, entities)
    for source, target in correspondence.items():
        if source.ShapeType() != "Vertex":
            continue
        original = BRep_Tool.Pnt_s(source.wrapped).Coord()
        point = entities[target].VertexGeometry()
        written = tuple(point.CoordinatesValue(i) for i in (1, 2, 3))
        if (original != BRep_Tool.Pnt_s(target.wrapped).Coord() or original != written
                or any(_step_value(value, real_format=real_format)[0] != Fraction(value) for value in written)):
            raise ValueError("STEP loft does not preserve its exact world vertex")
    if real_format == "bounded-17":
        _write_baked_step(writer, path)
    elif writer.Write(str(path)) != IFSelect_RetDone:
        raise ValueError("STEP writer failed")
